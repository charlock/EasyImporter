"""导入任务：提交、查询、取消、重试、人工核对、范围预估、错误报告。"""

import gzip
import shutil
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from openpyxl import Workbook
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.connectors.pool import get_target
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import ApiError
from app.core.security import (
    current_session,
    current_user,
    ensure_member,
    require_admin_write,
)
from app.models.entities import (
    CANCELLED,
    FAILED,
    QUEUED,
    RUNNING,
    SUCCEEDED,
    TERMINAL_STATUSES,
    UNKNOWN,
    Datasource,
    ImportError,
    ImportLog,
    ImportTask,
    TableLock,
    Template,
    TemplateVersion,
    User,
)
from app.schemas.dto import (
    ImportErrorOut,
    ImportLogOut,
    ImportMeta,
    ExportSqlIn,
    ImportOut,
    Mapping,
    Page,
    PreviewScopeIn,
    ResolveIn,
)
from app.rules.engine import build_rules, validate_row
from app.services.imports import read_rows, resolve_constant
from app.services.sql_export import (
    DIALECTS,
    ExportColumn,
    ExportError,
    ExportTable,
    build_script,
)
from app.services.table_inference import infer_column_type
from app.services.templates import mapped_columns

router = APIRouter(tags=["imports"])

XLSX_MAGIC = b"PK"


def _out(task: ImportTask, operator: str = "", datasource_type: str = "") -> ImportOut:
    return ImportOut(
        id=task.id, status=task.status, template_id=task.template_id,
        template_version=task.template_version, operator=operator, file_name=task.file_name,
        target_table=task.target_table, datasource_type=datasource_type,
        strategy=task.strategy, row_count=task.row_count, processed=task.processed,
        inserted=task.inserted, updated=task.updated, deleted=task.deleted,
        counts_exact=task.counts_exact, error_count=task.error_count, failure_code=task.failure_code,
        failure_message=task.failure_message, created_at=task.created_at, started_at=task.started_at,
        finished_at=task.finished_at,
        cleared_at=task.cleared_at, cleared_rows=task.cleared_rows,
    )


@router.post("/workspaces/{workspace_id}/imports", status_code=202, response_model=ImportOut)
def submit_import(
    workspace_id: int,
    meta: str = Form(),
    file: UploadFile = File(),
    rows: UploadFile = File(),
    user: User = Depends(current_session),
    db: Session = Depends(get_session),
):
    ensure_member(db, user, workspace_id)
    try:
        payload = ImportMeta.model_validate_json(meta)
    except ValueError as exc:
        raise ApiError("VALIDATION_FAILED", {"field": "meta"}) from exc

    template = db.get(Template, payload.template_id)
    if template is None or template.workspace_id != workspace_id:
        raise ApiError("NOT_FOUND")
    if template.current_version != payload.template_version:
        raise ApiError("TEMPLATE_VERSION_CHANGED",
                       {"current": template.current_version, "submitted": payload.template_version})
    version = db.get(TemplateVersion, (template.id, payload.template_version))

    content = file.file.read()
    if not file.filename or not file.filename.lower().endswith(".xlsx") or not content.startswith(XLSX_MAGIC):
        raise ApiError("INVALID_FILE_TYPE")
    if len(content) > get_settings().upload_max_mb * 1024 * 1024:
        raise ApiError("PAYLOAD_TOO_LARGE", {"limit_mb": get_settings().upload_max_mb})

    task = ImportTask(
        workspace_id=workspace_id, template_id=template.id, template_version=payload.template_version,
        datasource_id=version.datasource_id, target_schema=version.target_schema,
        target_table=version.target_table, strategy=version.strategy, operator_id=user.id,
        file_name=file.filename or "", row_count=payload.row_count,
    )
    db.add(task)
    db.flush()

    directory = Path(get_settings().upload_dir) / str(task.id)
    directory.mkdir(parents=True, exist_ok=True)
    file_path = directory / "source.xlsx"
    rows_path = directory / "rows.jsonl.gz"
    file_path.write_bytes(content)
    _store_rows(rows, rows_path, payload.row_count)
    task.file_path = str(file_path)
    task.rows_path = str(rows_path)
    db.commit()
    return _out(task, user.username)


def _store_rows(upload: UploadFile, destination: Path, declared: int) -> None:
    """解压校验行数后原样落盘。超过解压上限立即中止，防止 gzip 炸弹。"""
    raw = upload.file.read()
    limit = get_settings().rows_max_mb * 1024 * 1024
    try:
        with gzip.GzipFile(fileobj=_Bytes(raw)) as handle:
            total = 0
            count = 0
            chunks = []
            while chunk := handle.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise ApiError("PAYLOAD_TOO_LARGE", {"limit_mb": get_settings().rows_max_mb})
                chunks.append(chunk)
                count += chunk.count(b"\n")
    except ApiError:
        raise
    except (OSError, EOFError, gzip.BadGzipFile) as exc:
        raise ApiError("VALIDATION_FAILED", {"field": "rows"}) from exc
    text = b"".join(chunks)
    actual = len([line for line in text.split(b"\n") if line.strip()])
    if actual != declared:
        raise ApiError("ROW_COUNT_MISMATCH", {"declared": declared, "actual": actual})
    destination.write_bytes(raw)


class _Bytes:
    def __init__(self, data: bytes):
        self._data = data
        self._pos = 0

    def read(self, size: int = -1) -> bytes:
        if size < 0:
            size = len(self._data) - self._pos
        chunk = self._data[self._pos:self._pos + size]
        self._pos += len(chunk)
        return chunk


@router.get("/workspaces/{workspace_id}/imports", response_model=Page)
def list_imports(workspace_id: int, status: str | None = None, template_id: int | None = None,
                 page: int = 1, size: int = 20, user: User = Depends(current_user),
                 db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    size = max(1, min(size, 100))
    query = select(ImportTask).where(ImportTask.workspace_id == workspace_id)
    if status:
        query = query.where(ImportTask.status == status)
    if template_id:
        query = query.where(ImportTask.template_id == template_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    tasks = db.scalars(query.order_by(ImportTask.id.desc()).offset((page - 1) * size).limit(size)).all()
    names = _operator_names(db, tasks)
    types = dict(db.execute(select(Datasource.id, Datasource.db_type)).all())
    return Page(items=[_out(task, names.get(task.operator_id, ""),
                            types.get(task.datasource_id, "")).model_dump() for task in tasks],
                total=total or 0, page=page, size=size)


@router.get("/workspaces/{workspace_id}/imports/{import_id}", response_model=ImportOut)
def get_import(workspace_id: int, import_id: int, user: User = Depends(current_user),
               db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    operator = db.get(User, task.operator_id)
    datasource = db.get(Datasource, task.datasource_id)
    return _out(task, operator.username if operator else "",
                datasource.db_type if datasource else "")


@router.delete("/workspaces/{workspace_id}/imports/{import_id}")
def delete_import(workspace_id: int, import_id: int, user: User = Depends(require_admin_write),
                  db: Session = Depends(get_session)):
    """删除导入记录：仅管理员；仅终态（SUCCEEDED / FAILED / CANCELLED / UNKNOWN）
    与未被认领的 QUEUED 可删。RUNNING / COMMITTING 与已被 worker 认领的 QUEUED
    拒绝 409。任务行用带状态条件的删除：状态在检查与删除之间被推进时删 0 行，
    整个事务回滚，避免删掉正在执行的任务。"""
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    shared_paths = _shared_paths(db, task)
    db.query(ImportLog).filter(ImportLog.import_id == task.id).delete()
    db.query(ImportError).filter(ImportError.import_id == task.id).delete()
    db.query(TableLock).filter(TableLock.import_id == task.id).delete()
    # 重试副本的 retry_of 指向本任务：先置空，避免外键阻止删除。
    db.query(ImportTask).filter(ImportTask.retry_of == task.id).update({"retry_of": None})
    removed = db.query(ImportTask).filter(
        ImportTask.id == task.id,
        or_(ImportTask.status.in_(TERMINAL_STATUSES),
            and_(ImportTask.status == QUEUED, ImportTask.worker_id == "")),
    ).delete(synchronize_session=False)
    if removed == 0:
        db.rollback()
        current = db.get(ImportTask, import_id)
        raise ApiError("IMPORT_NOT_DELETABLE",
                       {"status": current.status if current is not None else task.status})
    db.commit()
    _remove_task_files(task, shared_paths)
    return {"ok": True}


def _shared_paths(db: Session, task: ImportTask) -> set[str]:
    """被其他任务（重试副本共用同一份文件）引用的磁盘路径，删除时不动。"""
    shared: set[str] = set()
    for raw in (task.file_path, task.rows_path, task.report_path):
        if not raw:
            continue
        others = db.scalar(select(func.count()).select_from(ImportTask).where(
            or_(ImportTask.file_path == raw, ImportTask.rows_path == raw,
                ImportTask.report_path == raw),
            ImportTask.id != task.id))
        if others:
            shared.add(raw)
    return shared


def _remove_task_files(task: ImportTask, shared_paths: set[str]) -> None:
    """删任务的磁盘文件（源文件、行数据、报告），不存在时不报错。
    源文件未被共用时整个任务目录（含按需生成的错误报告）一并删除；
    共用时只删本任务独占的路径。"""
    if task.file_path and task.file_path not in shared_paths:
        directory = Path(task.file_path).parent
        if (directory.name == str(task.id)
                and directory.parent == Path(get_settings().upload_dir)):
            shutil.rmtree(directory, ignore_errors=True)
            return
    for raw in (task.file_path, task.rows_path, task.report_path):
        if not raw or raw in shared_paths:
            continue
        try:
            Path(raw).unlink(missing_ok=True)
        except OSError:
            pass


@router.get("/workspaces/{workspace_id}/imports/{import_id}/logs", response_model=list[ImportLogOut])
def import_logs(workspace_id: int, import_id: int, after_id: int = 0, user: User = Depends(current_user),
                db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    _task(db, workspace_id, import_id)
    logs = db.scalars(select(ImportLog).where(ImportLog.import_id == import_id, ImportLog.id > after_id)
                      .order_by(ImportLog.id).limit(500)).all()
    return [ImportLogOut(id=item.id, ts=item.ts, level=item.level, code=item.code, params=item.params,
                         message=item.message) for item in logs]


@router.get("/workspaces/{workspace_id}/imports/{import_id}/errors", response_model=Page)
def import_errors(workspace_id: int, import_id: int, page: int = 1, size: int = 50,
                  user: User = Depends(current_user), db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    size = max(1, min(size, 100))
    query = select(ImportError).where(ImportError.import_id == import_id)
    items = db.scalars(query.order_by(ImportError.id).offset((page - 1) * size).limit(size)).all()
    return Page(items=[ImportErrorOut(id=item.id, row_no=item.row_no, column=item.column, code=item.code,
                                      params=item.params).model_dump() for item in items],
                total=task.error_count, page=page, size=size)


@router.get("/workspaces/{workspace_id}/imports/{import_id}/file")
def download_file(workspace_id: int, import_id: int, user: User = Depends(current_user),
                  db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    if not task.file_path or not Path(task.file_path).exists():
        raise ApiError("IMPORT_FILES_EXPIRED")
    return FileResponse(task.file_path, filename=f"import-{task.id}.xlsx")


@router.get("/workspaces/{workspace_id}/imports/{import_id}/error-report")
def error_report(workspace_id: int, import_id: int, user: User = Depends(current_user),
                 db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    if not task.rows_path or not Path(task.rows_path).exists():
        raise ApiError("IMPORT_FILES_EXPIRED")
    errors = db.scalars(select(ImportError).where(ImportError.import_id == import_id)).all()
    by_row: dict[int, list[str]] = {}
    for error in errors:
        by_row.setdefault(error.row_no, []).append(f"{error.column}: {error.code}")
    workbook = Workbook()
    sheet = workbook.active
    rows = read_rows(task.rows_path)
    headers = sorted({key for row in rows for key in row if key != "_row"}) + ["错误说明"]
    sheet.append(headers)
    for row in rows:
        sheet.append([row.get(key, "") for key in headers[:-1]]
                     + ["; ".join(by_row.get(int(row.get("_row", 0)), []))])
    destination = Path(get_settings().upload_dir) / str(task.id) / "error-report.xlsx"
    workbook.save(destination)
    return FileResponse(destination, filename=f"import-{task.id}-errors.xlsx")


@router.post("/workspaces/{workspace_id}/imports/{import_id}/cancel")
def cancel_import(workspace_id: int, import_id: int, user: User = Depends(current_session),
                  db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    if task.status == QUEUED:
        task.status = CANCELLED
        task.finished_at = datetime.now(UTC)
    elif task.status == RUNNING:
        task.cancel_requested = True
    else:
        raise ApiError("IMPORT_NOT_RETRYABLE")
    db.commit()
    return {"ok": True}


@router.post("/workspaces/{workspace_id}/imports/{import_id}/retry", status_code=202, response_model=ImportOut)
def retry_import(workspace_id: int, import_id: int, user: User = Depends(current_session),
                 db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    if task.status not in {FAILED, CANCELLED}:
        raise ApiError("IMPORT_NOT_RETRYABLE", {"status": task.status})
    if not task.file_path or not Path(task.file_path).exists():
        raise ApiError("IMPORT_FILES_EXPIRED")
    clone = ImportTask(
        workspace_id=workspace_id, template_id=task.template_id, template_version=task.template_version,
        datasource_id=task.datasource_id, target_schema=task.target_schema, target_table=task.target_table,
        strategy=task.strategy, operator_id=user.id, file_name=task.file_name,
        file_path=task.file_path, rows_path=task.rows_path,
        row_count=task.row_count, retry_of=task.id,
    )
    db.add(clone)
    db.commit()
    return _out(clone, user.username)


@router.post("/workspaces/{workspace_id}/imports/{import_id}/resolve", response_model=ImportOut)
def resolve_import(workspace_id: int, import_id: int, payload: ResolveIn,
                   user: User = Depends(require_admin_write), db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    if task.status != UNKNOWN:
        raise ApiError("IMPORT_NOT_RESOLVABLE")
    if payload.outcome == "CONFIRMED_WRITTEN":
        task.status = SUCCEEDED
    elif payload.outcome == "CONFIRMED_NOT_WRITTEN":
        task.status = FAILED
        task.failure_code = "CONFIRMED_NOT_WRITTEN"
    else:
        raise ApiError("VALIDATION_FAILED", {"field": "outcome"})
    db.commit()
    return _out(task)


@router.post("/workspaces/{workspace_id}/imports/export-sql")
def export_sql(workspace_id: int, payload: ExportSqlIn,
               user: User = Depends(current_user), db: Session = Depends(get_session)):
    """导出成功导入记录的 DDL + 数据为可执行 SQL（单条或勾选批量）。

    preview=true 时返回 JSON 预览（表清单、每表前 20 行样本、SQL 头部、跳过
    与警告清单），否则返回 .sql 文件。批量按目标表合并：同表多条记录 DDL
    只生成一次、数据合并；非成功记录与行数据已过期的记录跳过并在预览里
    列明，全部不可导出时 422。
    """
    ensure_member(db, user, workspace_id)
    if payload.dialect not in DIALECTS:
        raise ApiError("VALIDATION_FAILED", {"field": "dialect"})
    if payload.content not in {"both", "ddl", "data"}:
        raise ApiError("VALIDATION_FAILED", {"field": "content"})
    if payload.syntax not in {"insert", "upsert"}:
        raise ApiError("VALIDATION_FAILED", {"field": "syntax"})
    if payload.create_mode not in {"if_not_exists", "drop", "plain"}:
        raise ApiError("VALIDATION_FAILED", {"field": "create_mode"})
    if payload.target_table and len(payload.import_ids) > 1:
        raise ApiError("VALIDATION_FAILED", {"field": "target_table"})

    skipped: list[dict] = []
    warnings: list[str] = []
    tables: dict[tuple[str, str], ExportTable] = {}
    source_dialect = payload.dialect
    total_rows = 0
    for import_id in dict.fromkeys(payload.import_ids):
        task = db.get(ImportTask, import_id)
        if task is None or task.workspace_id != workspace_id:
            skipped.append({"import_id": import_id, "reason": "记录不存在"})
            continue
        if task.status != SUCCEEDED:
            skipped.append({"import_id": import_id, "reason": f"状态为 {task.status}，仅成功记录可导出"})
            continue
        if not task.rows_path or not Path(task.rows_path).exists():
            skipped.append({"import_id": import_id, "reason": "行数据已过保留期被清理"})
            continue
        version = db.get(TemplateVersion, (task.template_id, task.template_version))
        datasource = db.get(Datasource, task.datasource_id)
        if version is None or datasource is None:
            skipped.append({"import_id": import_id, "reason": "模板版本或数据源已不存在"})
            continue
        source_dialect = datasource.db_type
        raw_rows = read_rows(task.rows_path)
        mapping = Mapping.model_validate(version.mapping)
        data_columns = sorted(mapped_columns(mapping))
        operator = db.get(User, task.operator_id)
        schema_name = payload.target_schema if payload.target_schema is not None else task.target_schema
        table_name = payload.target_table or task.target_table

        # DDL 优先源库真实结构（全表列 + 主键/唯一键/注释）；连不上或表已
        # 变更时降级为按映射列数据推断，并记警告。数据清洗与 worker 一致：
        # 有真实结构时走 validate_row（类型转换 + 默认值），否则原样 + 常量。
        columns: list[ExportColumn] = []
        primary_keys: list[str] = []
        unique_keys: list[tuple[str, ...]] = []
        ddl_source = "live"
        rows: list[dict] = []
        try:
            table_schema = get_target(datasource).get_table_schema(
                task.target_schema or None, task.target_table)
            if not table_schema.columns:
                raise ValueError("源表无列")
            columns = [ExportColumn(name=column.name, type=column.type,
                                    nullable=column.nullable, comment=column.comment,
                                    default=column.default,
                                    is_primary_key=column.is_primary_key)
                       for column in table_schema.columns]
            primary_keys = [column.name for column in table_schema.columns if column.is_primary_key]
            unique_keys = [tuple(key.columns) for key in table_schema.unique_keys]
            rules = [rule for rule in build_rules(table_schema.columns, version.rule_overrides)
                     if rule.db_column in mapped_columns(mapping)]
            for raw in raw_rows:
                cleaned, _errors, _defaults = validate_row(rules, raw, int(raw.get("_row", 0)))
                rows.append(cleaned)
        except Exception as exc:  # 源库不可达/表变更：推断降级，不阻断导出
            ddl_source = "inferred"
            warnings.append(f"记录 #{task.id}：源库结构读取失败（{type(exc).__name__}），"
                            "DDL 已按数据推断，类型与约束请核对")
            rows = [{column: raw.get(column) for column in data_columns} for raw in raw_rows]
            columns = [ExportColumn(
                name=column,
                type=infer_column_type([row.get(column) for row in rows][:500]),
                nullable=any(row.get(column) in (None, "") for row in rows),
            ) for column in data_columns]
        for constant in mapping.constants:
            if constant.require_input:
                continue  # 自定义列：保留用户填入并随行提交的值
            value = resolve_constant(constant.value, task, operator.username if operator else "")
            for row in rows:
                row[constant.db_column] = value
        total_rows += len(rows)
        if total_rows > 500_000:
            raise ApiError("VALIDATION_FAILED", {"field": "import_ids"},
                           "导出行数超过 50 万，请分批勾选")

        key = (schema_name, table_name)
        existing = tables.get(key)
        if existing is None:
            tables[key] = ExportTable(
                schema=schema_name, table=table_name, columns=columns,
                data_columns=data_columns, rows=rows, primary_keys=primary_keys,
                unique_keys=unique_keys, business_keys=list(version.business_keys),
                ddl_source=ddl_source, import_ids=[task.id])
        else:
            existing.rows.extend(rows)
            existing.import_ids.append(task.id)
            for column in data_columns:
                if column not in existing.data_columns:
                    existing.data_columns.append(column)
            known = {column.name for column in existing.columns}
            for column in columns:
                if column.name not in known:
                    existing.columns.append(column)
            if ddl_source == "inferred":
                existing.ddl_source = "inferred"
    if not tables:
        raise ApiError("VALIDATION_FAILED", {"field": "import_ids"},
                       "所选记录均不可导出（仅成功且行数据未过期的记录可导出）")
    if payload.syntax == "upsert":
        for table in tables.values():
            keys = [k for k in (table.business_keys or table.primary_keys) if k in table.data_columns]
            if not keys:
                raise ApiError("VALIDATION_FAILED", {"field": "syntax"},
                               f"表 {table.table} 没有业务键，无法生成 UPSERT，请改用普通 INSERT")
    dialect_label = {"postgres": "PostgreSQL", "mysql": "MySQL", "dameng": "达梦 DM8"}[payload.dialect]
    header = [
        f"EasyImporter 导出 · 目标环境 {dialect_label} · "
        f"{'DDL + 数据' if payload.content == 'both' else '仅 DDL' if payload.content == 'ddl' else '仅数据'}"
        f" · {'UPSERT' if payload.syntax == 'upsert' else 'INSERT'}",
        f"导出时间 {datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%S UTC')} · 共 {len(tables)} 张表、{total_rows} 行",
    ]
    if skipped:
        header.append("已跳过记录：" + "；".join(f"#{item['import_id']} {item['reason']}" for item in skipped))
    try:
        script = build_script(list(tables.values()), payload.dialect, payload.content,
                              payload.syntax, payload.create_mode, payload.transaction,
                              source_dialect, header)
    except ExportError as exc:
        raise ApiError("VALIDATION_FAILED", {"field": "target"}, str(exc)) from exc
    if payload.preview:
        def sample(table: ExportTable) -> tuple[list[dict], int]:
            rows = table.rows
            if payload.preview_filter:
                needle = payload.preview_filter.lower()
                rows = [row for row in rows if any(
                    needle in str(row.get(column, "")).lower()
                    for column in table.data_columns)]
            if payload.preview_sort in table.data_columns:
                rows = sorted(rows, key=lambda row: (
                    row.get(payload.preview_sort) is None,
                    str(row.get(payload.preview_sort, ""))),
                    reverse=payload.preview_desc)
            total = len(rows)
            start = (payload.preview_page - 1) * payload.preview_size
            page_rows = rows[start:start + payload.preview_size]
            return ([{column: row.get(column) for column in table.data_columns}
                     for row in page_rows], total)

        table_items = []
        for table in tables.values():
            key = f"{table.schema}.{table.table}" if table.schema else table.table
            if payload.preview_table and key != payload.preview_table:
                sample_rows, filtered = [], len(table.rows)
            else:
                sample_rows, filtered = sample(table)
            table_items.append({
                "schema": table.schema, "table": table.table,
                "import_ids": table.import_ids, "row_count": len(table.rows),
                "filtered_count": filtered,
                "columns": table.data_columns, "ddl_source": table.ddl_source,
                "business_keys": table.business_keys or table.primary_keys,
                "sample_rows": sample_rows,
            })
        return {
            "tables": table_items,
            "total_rows": total_rows,
            "skipped": skipped,
            "warnings": warnings,
            "sql_preview": "\n".join(script.splitlines()[:200]),
            "sql_bytes": len(script.encode()),
        }
    filename = (f"easyimporter-{list(tables.values())[0].table}.sql" if len(tables) == 1
                else f"easyimporter-export-{len(tables)}tables.sql")
    return PlainTextResponse(script, media_type="application/sql",
                             headers={"Content-Disposition": f'attachment; filename="{filename}"'})


def _clear_plan(db: Session, task: ImportTask):
    """清除已导入数据的匹配计划：匹配列、去重元组、警告。

    匹配列优先业务键（模板定义），无业务键时用全部映射列精确匹配。
    行值清洗与 worker/导出口径一致（类型转换、默认值、常量；自定义列
    保留填入值）。另备 legacy 元组：修复前 require_input 常量被模板空值
    覆盖写入，精确匹配不到时用空值再匹配。
    """
    version = db.get(TemplateVersion, (task.template_id, task.template_version))
    datasource = db.get(Datasource, task.datasource_id)
    if version is None or datasource is None:
        raise ApiError("NOT_FOUND")
    if not task.rows_path or not Path(task.rows_path).exists():
        raise ApiError("IMPORT_FILES_EXPIRED")
    raw_rows = read_rows(task.rows_path)
    mapping = Mapping.model_validate(version.mapping)
    mapped = mapped_columns(mapping)
    operator = db.get(User, task.operator_id)
    rows: list[dict] = []
    try:
        table_schema = get_target(datasource).get_table_schema(
            task.target_schema or None, task.target_table)
        rules = [rule for rule in build_rules(table_schema.columns, version.rule_overrides)
                 if rule.db_column in mapped]
        for raw in raw_rows:
            cleaned, _errors, _defaults = validate_row(rules, raw, int(raw.get("_row", 0)))
            rows.append(cleaned)
    except ApiError:
        raise
    except Exception:
        rows = [{column: raw.get(column) for column in mapped} for raw in raw_rows]
    for constant in mapping.constants:
        if constant.require_input:
            continue
        value = resolve_constant(constant.value, task, operator.username if operator else "")
        for row in rows:
            row[constant.db_column] = value
    keys = [key for key in version.business_keys if key in mapped]
    columns = keys or sorted(mapped)
    tuples = list({tuple(row.get(column) for column in columns) for row in rows})
    legacy_columns = [constant.db_column for constant in mapping.constants
                      if constant.require_input and constant.db_column in columns]
    legacy_tuples = None
    if legacy_columns:
        legacy_tuples = list({
            tuple(None if column in legacy_columns else row.get(column) for column in columns)
            for row in rows})
    warnings = []
    if task.strategy == "UPSERT":
        warnings.append("该记录为 UPSERT 策略：被更新的存量行删除后无法恢复原值")
    if task.strategy == "REPLACE_SCOPE":
        warnings.append("该记录为范围替换策略：当时被删除的旧数据无法恢复")
    if not keys:
        warnings.append("模板未定义业务键，按全部映射列精确匹配")
    return datasource, columns, tuples, legacy_tuples, warnings


def _clear_match(db: Session, task: ImportTask):
    datasource, columns, tuples, legacy_tuples, warnings = _clear_plan(db, task)
    target = get_target(datasource)
    try:
        matched = target.count_matching(task.target_schema, task.target_table, columns, tuples)
        mode = "exact"
        if matched == 0 and legacy_tuples:
            legacy_matched = target.count_matching(
                task.target_schema, task.target_table, columns, legacy_tuples)
            if legacy_matched:
                matched, tuples, mode = legacy_matched, legacy_tuples, "legacy"
                warnings.append("按自定义列为空匹配（修复前填入值未写入目标库）")
    except Exception as exc:
        raise ApiError("DATASOURCE_UNREACHABLE", {"reason": type(exc).__name__}) from exc
    return target, columns, tuples, matched, mode, warnings


@router.post("/workspaces/{workspace_id}/imports/{import_id}/clear-data/preview")
def clear_data_preview(workspace_id: int, import_id: int,
                       user: User = Depends(require_admin_write),
                       db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    if task.status != SUCCEEDED:
        raise ApiError("VALIDATION_FAILED", {"field": "status"}, "仅成功记录可清除已导入数据")
    if task.cleared_at is not None:
        raise ApiError("VALIDATION_FAILED", {"field": "status"}, "该记录已清除过")
    _target, columns, _tuples, matched, mode, warnings = _clear_match(db, task)
    if matched > task.row_count:
        warnings.append(f"匹配行数 {matched} 多于本记录行数 {task.row_count}，可能含同键存量数据")
    return {"import_id": task.id, "target_schema": task.target_schema,
            "target_table": task.target_table, "row_count": task.row_count,
            "matched": matched, "match_columns": columns, "match_mode": mode,
            "warnings": warnings}


@router.post("/workspaces/{workspace_id}/imports/{import_id}/clear-data")
def clear_data(workspace_id: int, import_id: int,
               user: User = Depends(require_admin_write),
               db: Session = Depends(get_session)):
    """清除本记录已写入目标库的数据（管理员、成功记录、仅一次）。

    目标库一个事务内精确匹配删除；记录保留并标记 cleared_at/cleared_rows，
    执行日志留痕。删记录本身仍走 DELETE 记录接口。
    """
    ensure_member(db, user, workspace_id)
    task = _task(db, workspace_id, import_id)
    if task.status != SUCCEEDED:
        raise ApiError("VALIDATION_FAILED", {"field": "status"}, "仅成功记录可清除已导入数据")
    if task.cleared_at is not None:
        raise ApiError("VALIDATION_FAILED", {"field": "status"}, "该记录已清除过")
    target, columns, tuples, matched, mode, _warnings = _clear_match(db, task)
    try:
        deleted = target.delete_matching(task.target_schema, task.target_table, columns, tuples)
    except Exception as exc:
        raise ApiError("DATASOURCE_UNREACHABLE", {"reason": type(exc).__name__}) from exc
    task.cleared_at = datetime.now(UTC)
    task.cleared_rows = deleted
    db.add(ImportLog(import_id=task.id, level="WARNING", code="DATA_CLEARED",
                     params={"deleted": deleted, "matched": matched, "mode": mode,
                             "columns": columns},
                     message=f"管理员 {user.username} 清除已导入数据 {deleted} 行"))
    db.commit()
    operator = db.get(User, task.operator_id)
    return _out(task, operator.username if operator else "")


@router.post("/workspaces/{workspace_id}/imports/preview-scope")
def preview_scope(workspace_id: int, payload: PreviewScopeIn, user: User = Depends(current_user),
                  db: Session = Depends(get_session)):
    ensure_member(db, user, workspace_id)
    template = db.get(Template, payload.template_id)
    if template is None or template.workspace_id != workspace_id:
        raise ApiError("NOT_FOUND")
    if template.current_version != payload.template_version:
        raise ApiError("TEMPLATE_VERSION_CHANGED")
    version = db.get(TemplateVersion, (template.id, payload.template_version))
    datasource = db.get(Datasource, version.datasource_id)
    try:
        count = get_target(datasource).count_scope(version.target_schema, version.target_table,
                                                   version.scope_columns, payload.scopes)
    except Exception as exc:
        raise ApiError("DATASOURCE_UNREACHABLE", {"reason": type(exc).__name__}) from exc
    return {"estimated_delete": count, "scope_count": len(payload.scopes)}


def _task(db: Session, workspace_id: int, import_id: int) -> ImportTask:
    task = db.get(ImportTask, import_id)
    if task is None or task.workspace_id != workspace_id:
        raise ApiError("NOT_FOUND")
    return task


def _operator_names(db: Session, tasks: list[ImportTask]) -> dict[int, str]:
    ids = {task.operator_id for task in tasks}
    if not ids:
        return {}
    return dict(db.execute(select(User.id, User.username).where(User.id.in_(ids))).all())
