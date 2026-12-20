"""导入记录导出 SQL：生成器单测 + 端点（预览/下载/批量合并/跳过）。

覆盖：三方言 DDL 与类型转换、INSERT/UPSERT 语法、字符串转义、预览样本与
SQL 头部、批量同表合并、非成功记录跳过、源库不可达时推断降级。
"""

import gzip
import json

from app.connectors.base import ColumnInfo, TableSchema, UniqueKey
from app.models.entities import FAILED, SUCCEEDED, ImportTask
from app.services.sql_export import ExportColumn, ExportTable, build_script, literal, render_type
from test_core import _csrf, _login


def _table(rows=None):
    return ExportTable(
        schema="public", table="bills",
        columns=[
            ExportColumn("serial_no", "VARCHAR(64)", nullable=False, comment="流水号"),
            ExportColumn("month", "VARCHAR(16)", nullable=False),
            ExportColumn("amount", "DECIMAL(18,2)"),
            ExportColumn("paid", "BOOLEAN"),
        ],
        data_columns=["serial_no", "month", "amount", "paid"],
        rows=rows if rows is not None else [
            {"serial_no": "S'1", "month": "2026-01", "amount": 10.5, "paid": True},
            {"serial_no": "S2", "month": "2026-01", "amount": None, "paid": False},
        ],
        primary_keys=["serial_no", "month"],
        unique_keys=[("serial_no", "month")],
        business_keys=["serial_no", "month"],
        import_ids=[7],
    )


def test_render_type_cross_dialect():
    assert render_type("CHARACTER VARYING(255)", "mysql") == "VARCHAR(255)"
    assert render_type("TIMESTAMP WITHOUT TIME ZONE", "mysql") == "DATETIME"
    assert render_type("BOOLEAN", "mysql") == "TINYINT(1)"
    assert render_type("BOOLEAN", "dameng") == "BIT"
    assert render_type("NUMBER(9,0)", "postgres") == "INTEGER"
    assert render_type("DECIMAL(18,2)", "dameng") == "NUMBER(18,2)"
    assert render_type("TEXT", "dameng") == "CLOB"


def test_literal_escaping():
    assert literal("a'b", "postgres") == "'a''b'"
    assert literal("a'b\\c", "mysql") == "'a\\'b\\\\c'"
    assert literal(None, "postgres") == "NULL"
    assert literal("", "mysql") == "NULL"
    assert literal(True, "postgres") == "TRUE"
    assert literal(True, "dameng") == "1"


def test_script_postgres_upsert():
    script = build_script([_table()], "postgres", "both", "upsert",
                          "if_not_exists", True, "postgres", ["头"])
    assert 'CREATE TABLE IF NOT EXISTS "public"."bills"' in script
    assert 'PRIMARY KEY ("serial_no", "month")' in script
    assert "COMMENT ON COLUMN" in script and "流水号" in script
    assert "ON CONFLICT (\"serial_no\", \"month\") DO UPDATE SET" in script
    assert "'S''1'" in script
    assert script.startswith("-- 头\nBEGIN;")
    assert script.rstrip().endswith("COMMIT;")


def test_script_mysql_and_dameng():
    mysql = build_script([_table()], "mysql", "both", "upsert",
                         "drop", False, "postgres", ["头"])
    assert "DROP TABLE IF EXISTS `public`.`bills`;" in mysql
    assert "ON DUPLICATE KEY UPDATE" in mysql
    assert "COMMENT '流水号'" in mysql
    dameng = build_script([_table()], "dameng", "data", "upsert",
                          "if_not_exists", False, "postgres", ["头"])
    assert "MERGE INTO" in dameng and "FROM DUAL" in dameng
    assert "CREATE TABLE" not in dameng


class _FakeTarget:
    def get_table_schema(self, schema, table):
        return TableSchema(schema="", table_name="bills", columns=[
            ColumnInfo("serial_no", "VARCHAR(64)", nullable=False, comment="流水号"),
            ColumnInfo("month", "VARCHAR(16)", nullable=False),
            ColumnInfo("amount", "DECIMAL(18,2)", nullable=True),
            ColumnInfo("period", "VARCHAR(16)", nullable=True),
        ], unique_keys=[UniqueKey("uk", ("serial_no", "month"))])


def _setup(client, monkeypatch, fake=True):
    me = _login(client)
    headers = _csrf(client, me)
    workspace = client.post("/api/v1/workspaces", json={"name": "财务部"}, headers=headers).json()
    monkeypatch.setattr("app.api.templates.get_target", lambda item: _FakeTarget())
    if fake:
        monkeypatch.setattr("app.api.imports.get_target", lambda item: _FakeTarget())
    datasource = client.post("/api/v1/datasources", json={
        "name": "财务库", "db_type": "postgres", "host": "127.0.0.1", "port": 5432,
        "database": "finance", "username": "ei", "password": "secret"}, headers=headers).json()
    template = client.post(f"/api/v1/workspaces/{workspace['id']}/templates", json={
        "name": "水单", "datasource_id": datasource["id"], "target_table": "bills",
        "strategy": "UPSERT", "business_keys": ["serial_no", "month"],
        "mapping": {"columns": [{"excel_path": ["流水号"], "db_column": "serial_no"},
                                {"excel_path": ["月份"], "db_column": "month"},
                                {"excel_path": ["金额"], "db_column": "amount"}]}}, headers=headers)
    assert template.status_code == 200, template.text
    return workspace["id"], template.json()["id"], headers


def _submit(client, workspace_id, template_id, headers, serial):
    rows = gzip.compress((json.dumps({"_row": 2, "serial_no": serial, "month": "2026-01",
                                      "amount": "10"}) + "\n").encode())
    response = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports",
        data={"meta": json.dumps({"template_id": template_id, "template_version": 1,
                                  "row_count": 1})},
        files={"file": ("水单.xlsx", b"PK\x03\x04fake", "application/octet-stream"),
               "rows": ("rows.jsonl.gz", rows, "application/gzip")},
        headers=headers)
    assert response.status_code == 202, response.text
    return response.json()["id"]


def _set_status(env, import_id, status):
    from app.core.db import SessionLocal

    with SessionLocal() as db:
        task = db.get(ImportTask, import_id)
        task.status = status
        db.commit()


def test_export_preview_and_download_batch(env, monkeypatch):
    client, _tmp = env
    workspace_id, template_id, headers = _setup(client, monkeypatch)
    first = _submit(client, workspace_id, template_id, headers, "S1")
    second = _submit(client, workspace_id, template_id, headers, "S2")
    failed = _submit(client, workspace_id, template_id, headers, "S3")
    _set_status(env, first, SUCCEEDED)
    _set_status(env, second, SUCCEEDED)
    _set_status(env, failed, FAILED)

    preview = client.post(f"/api/v1/workspaces/{workspace_id}/imports/export-sql", json={
        "import_ids": [first, second, failed], "dialect": "mysql", "preview": True},
        headers=headers)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert len(body["tables"]) == 1  # 同表合并
    assert body["tables"][0]["row_count"] == 2
    assert body["tables"][0]["ddl_source"] == "live"
    assert body["tables"][0]["sample_rows"][0]["serial_no"] == "S1"
    assert body["skipped"][0]["import_id"] == failed
    assert "CREATE TABLE IF NOT EXISTS `bills`" in body["sql_preview"]

    download = client.post(f"/api/v1/workspaces/{workspace_id}/imports/export-sql", json={
        "import_ids": [first, second], "dialect": "postgres", "syntax": "upsert",
        "target_schema": "archive", "target_table": "bills_2026"}, headers=headers)
    assert download.status_code == 422  # 批量不允许改表名
    download = client.post(f"/api/v1/workspaces/{workspace_id}/imports/export-sql", json={
        "import_ids": [first], "dialect": "postgres", "syntax": "upsert",
        "target_schema": "archive", "target_table": "bills_2026"}, headers=headers)
    assert download.status_code == 200, download.text
    assert 'CREATE TABLE IF NOT EXISTS "archive"."bills_2026"' in download.text
    assert "ON CONFLICT" in download.text
    assert "bills_2026.sql" in download.headers["content-disposition"]


def test_export_inferred_fallback_and_all_skipped(env, monkeypatch):
    client, _tmp = env
    workspace_id, template_id, headers = _setup(client, monkeypatch, fake=False)

    def boom(item):
        raise ConnectionError("down")

    monkeypatch.setattr("app.api.imports.get_target", boom)
    only = _submit(client, workspace_id, template_id, headers, "S9")
    _set_status(env, only, SUCCEEDED)
    preview = client.post(f"/api/v1/workspaces/{workspace_id}/imports/export-sql", json={
        "import_ids": [only], "dialect": "dameng", "preview": True}, headers=headers)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["tables"][0]["ddl_source"] == "inferred"
    assert body["warnings"]

    rejected = client.post(f"/api/v1/workspaces/{workspace_id}/imports/export-sql", json={
        "import_ids": [99999], "dialect": "postgres", "preview": True}, headers=headers)
    assert rejected.status_code == 422


def test_export_keeps_require_input_constant(env, monkeypatch):
    """自定义列 period：用户填入值随行提交，导出不得被模板空值覆盖。"""
    client, _tmp = env
    me = _login(client)
    headers = _csrf(client, me)
    workspace = client.post("/api/v1/workspaces", json={"name": "财务部"}, headers=headers).json()
    monkeypatch.setattr("app.api.templates.get_target", lambda item: _FakeTarget())
    monkeypatch.setattr("app.api.imports.get_target", lambda item: _FakeTarget())
    datasource = client.post("/api/v1/datasources", json={
        "name": "财务库", "db_type": "postgres", "host": "127.0.0.1", "port": 5432,
        "database": "finance", "username": "ei", "password": "secret"}, headers=headers).json()
    template = client.post(f"/api/v1/workspaces/{workspace['id']}/templates", json={
        "name": "水单", "datasource_id": datasource["id"], "target_table": "bills",
        "strategy": "APPEND", "business_keys": [],
        "mapping": {"columns": [{"excel_path": ["流水号"], "db_column": "serial_no"},
                                {"excel_path": ["月份"], "db_column": "month"}],
                    "constants": [{"db_column": "period", "value": "",
                                   "require_input": True}]}}, headers=headers)
    assert template.status_code == 200, template.text
    rows = gzip.compress((json.dumps(
        {"_row": 2, "serial_no": "S1", "month": "2026-12", "period": "202612"}) + "\n").encode())
    response = client.post(
        f"/api/v1/workspaces/{workspace['id']}/imports",
        data={"meta": json.dumps({"template_id": template.json()["id"],
                                  "template_version": 1, "row_count": 1})},
        files={"file": ("水单.xlsx", b"PK\x03\x04fake", "application/octet-stream"),
               "rows": ("rows.jsonl.gz", rows, "application/gzip")},
        headers=headers)
    assert response.status_code == 202, response.text
    import_id = response.json()["id"]
    _set_status(env, import_id, SUCCEEDED)
    preview = client.post(
        f"/api/v1/workspaces/{workspace['id']}/imports/export-sql",
        json={"import_ids": [import_id], "dialect": "postgres", "preview": True},
        headers=headers)
    assert preview.status_code == 200, preview.text
    sample = preview.json()["tables"][0]["sample_rows"][0]
    assert sample["period"] == "202612"
    assert "'202612'" in preview.json()["sql_preview"]


class _ClearTarget(_FakeTarget):
    """记录 count/delete 调用的替身：精确匹配 0 行、legacy 空值匹配 1 行。"""

    def __init__(self):
        self.deleted = None

    def count_matching(self, schema, table, columns, tuples):
        return len(tuples)

    def delete_matching(self, schema, table, columns, tuples):
        self.deleted = (schema, table, columns, tuples)
        return 1


def test_clear_data_preview_execute_and_mark(env, monkeypatch):
    client, _tmp = env
    workspace_id, template_id, headers = _setup(client, monkeypatch)
    import_id = _submit(client, workspace_id, template_id, headers, "S1")
    _set_status(env, import_id, SUCCEEDED)
    fake = _ClearTarget()
    monkeypatch.setattr("app.api.imports.get_target", lambda item: fake)

    preview = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports/{import_id}/clear-data/preview",
        headers=headers)
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["matched"] == 1
    assert body["match_columns"] == ["serial_no", "month"]

    cleared = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports/{import_id}/clear-data",
        headers=headers)
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["cleared_rows"] == 1
    assert cleared.json()["cleared_at"]
    assert fake.deleted[1] == "bills"

    again = client.post(
        f"/api/v1/workspaces/{workspace_id}/imports/{import_id}/clear-data",
        headers=headers)
    assert again.status_code == 422
