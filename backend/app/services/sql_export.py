"""导入记录导出 SQL：把一条（或多条）成功导入的 DDL 与数据生成可执行脚本。

纯函数模块，不碰数据库：调用方负责取表结构（源库真实结构或推断结构）与行数据，
这里只做类型转换、标识符引用、字面量转义与语句拼装。目标方言三种：
postgres / mysql / dameng，与数据源 db_type 同名。
"""

import math
import re
from dataclasses import dataclass, field

from app.models.entities import DAMENG, MYSQL, POSTGRES

DIALECTS = {POSTGRES, MYSQL, DAMENG}
_IDENT = re.compile(r"^[\w一-鿿]+$")


class ExportError(ValueError):
    """导出参数或数据不合法，端点转 422。"""


@dataclass
class ExportColumn:
    name: str
    type: str  # 源库类型原文，如 VARCHAR(255) / numeric(18,4) / TIMESTAMP
    nullable: bool = True
    comment: str = ""
    default: str | None = None
    is_primary_key: bool = False


@dataclass
class ExportTable:
    schema: str
    table: str
    columns: list[ExportColumn]  # DDL 列（全表或推断列）
    data_columns: list[str]  # INSERT 列（映射列）
    rows: list[dict]
    primary_keys: list[str] = field(default_factory=list)
    unique_keys: list[tuple[str, ...]] = field(default_factory=list)
    business_keys: list[str] = field(default_factory=list)
    ddl_source: str = "live"  # live=源库真实结构 inferred=按数据推断
    import_ids: list[int] = field(default_factory=list)


def quote_ident(name: str, dialect: str) -> str:
    if not name or not _IDENT.match(name):
        raise ExportError(f"非法标识符: {name!r}")
    return f"`{name}`" if dialect == MYSQL else f'"{name}"'


def qualified(schema: str, table: str, dialect: str) -> str:
    if schema:
        return f"{quote_ident(schema, dialect)}.{quote_ident(table, dialect)}"
    return quote_ident(table, dialect)


# ---- 类型转换 -------------------------------------------------------------
# 源类型先归一成中间形态 (kind, length, precision, scale)，再按目标方言渲染。

def _parse_type(raw: str) -> tuple[str, int | None, int | None, int | None]:
    text = (raw or "").strip().upper()
    match = re.search(r"\((\d+)(?:\s*,\s*(\d+))?\)", text)
    first = int(match.group(1)) if match else None
    second = int(match.group(2)) if match and match.group(2) else None
    base = re.sub(r"\(.*\)", "", text).strip()
    base = re.sub(r"\s+", " ", base)
    if base in {"VARCHAR", "VARCHAR2", "CHARACTER VARYING", "NVARCHAR", "NVARCHAR2", "CHAR", "CHARACTER", "NCHAR"}:
        return "string", first or 255, None, None
    if base in {"TEXT", "CLOB", "NCLOB", "LONGTEXT", "MEDIUMTEXT", "TINYTEXT", "LONG"}:
        return "text", None, None, None
    if base in {"INT", "INTEGER", "INT4", "MEDIUMINT"}:
        return "int", None, None, None
    if base in {"BIGINT", "INT8"}:
        return "bigint", None, None, None
    if base in {"SMALLINT", "INT2", "TINYINT"}:
        # MySQL TINYINT(1) 是布尔惯例；达梦/PG 的 smallint 不是。
        if base == "TINYINT" and first == 1:
            return "bool", None, None, None
        return "smallint", None, None, None
    if base in {"BOOLEAN", "BOOL", "BIT"}:
        return "bool", None, None, None
    if base in {"NUMERIC", "DECIMAL", "NUMBER", "DEC"}:
        if second == 0 and first is not None and first <= 18:
            return ("int" if first <= 9 else "bigint"), None, None, None
        return "decimal", None, first or 18, second if second is not None else 4
    if base in {"FLOAT", "DOUBLE", "DOUBLE PRECISION", "REAL", "BINARY_FLOAT", "BINARY_DOUBLE"}:
        return "float", None, None, None
    if base == "DATE":
        return "date", None, None, None
    if base.startswith("TIMESTAMP") or base in {"DATETIME", "TIME"}:
        return "datetime", None, None, None
    if base in {"BLOB", "BYTEA", "BINARY", "VARBINARY", "LONGBLOB", "MEDIUMBLOB"}:
        return "blob", None, None, None
    if base in {"JSON", "JSONB"}:
        return "text", None, None, None
    # 未知类型按文本导出，数据仍可导入，头部注释会说明 DDL 来源。
    return "text", None, None, None


def render_type(raw: str, dialect: str) -> str:
    kind, length, precision, scale = _parse_type(raw)
    if kind == "string":
        if dialect == MYSQL and (length or 0) > 16383:
            return "TEXT"
        return f"VARCHAR({length})"
    table = {
        POSTGRES: {"text": "TEXT", "int": "INTEGER", "bigint": "BIGINT", "smallint": "SMALLINT",
                   "bool": "BOOLEAN", "float": "DOUBLE PRECISION", "date": "DATE",
                   "datetime": "TIMESTAMP", "blob": "BYTEA"},
        MYSQL: {"text": "TEXT", "int": "INT", "bigint": "BIGINT", "smallint": "SMALLINT",
                "bool": "TINYINT(1)", "float": "DOUBLE", "date": "DATE",
                "datetime": "DATETIME", "blob": "BLOB"},
        DAMENG: {"text": "CLOB", "int": "INTEGER", "bigint": "BIGINT", "smallint": "SMALLINT",
                 "bool": "BIT", "float": "DOUBLE", "date": "DATE",
                 "datetime": "TIMESTAMP", "blob": "BLOB"},
    }[dialect]
    if kind == "decimal":
        name = "NUMBER" if dialect == DAMENG else ("NUMERIC" if dialect == POSTGRES else "DECIMAL")
        return f"{name}({precision},{scale})"
    return table[kind]


# ---- 字面量 ----------------------------------------------------------------

def literal(value: object, dialect: str) -> str:
    if value is None or value == "":
        # 空字符串在导入校验里按空值处理（cleaned 为 None），原始行里残留的
        # 空串同样导为 NULL，与实际写入一致。
        return "NULL"
    if isinstance(value, bool):
        if dialect == POSTGRES:
            return "TRUE" if value else "FALSE"
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return "NULL"
        return repr(value)
    text = str(value)
    if dialect == MYSQL:
        text = text.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r")
        return f"'{text}'"
    return "'" + text.replace("'", "''") + "'"


# ---- DDL -------------------------------------------------------------------

def build_ddl(table: ExportTable, dialect: str, create_mode: str,
              source_dialect: str) -> str:
    """create_mode: if_not_exists / drop / plain。"""
    target = qualified(table.schema, table.table, dialect)
    lines: list[str] = []
    if create_mode == "drop":
        lines.append(f"DROP TABLE IF EXISTS {target};")
    definitions: list[str] = []
    for column in table.columns:
        definition = f"  {quote_ident(column.name, dialect)} {render_type(column.type, dialect)}"
        if not column.nullable:
            definition += " NOT NULL"
        # 默认值表达式只在同方言时原样保留，跨方言语法不可靠，直接丢弃。
        if column.default and dialect == source_dialect:
            definition += f" DEFAULT {column.default}"
        if dialect == MYSQL and column.comment:
            definition += f" COMMENT {literal(column.comment, dialect)}"
        definitions.append(definition)
    if table.primary_keys:
        joined = ", ".join(quote_ident(key, dialect) for key in table.primary_keys)
        definitions.append(f"  PRIMARY KEY ({joined})")
    seen_unique: set[tuple[str, ...]] = {tuple(table.primary_keys)} if table.primary_keys else set()
    for keys in table.unique_keys:
        if keys in seen_unique or not keys:
            continue
        seen_unique.add(keys)
        joined = ", ".join(quote_ident(key, dialect) for key in keys)
        name = "uq_" + table.table + "_" + "_".join(keys)
        if len(name) > 60:
            name = name[:60]
        definitions.append(f"  CONSTRAINT {quote_ident(name, dialect)} UNIQUE ({joined})")
    exists = "IF NOT EXISTS " if create_mode == "if_not_exists" else ""
    lines.append(f"CREATE TABLE {exists}{target} (\n" + ",\n".join(definitions) + "\n);")
    if dialect in {POSTGRES, DAMENG}:
        for column in table.columns:
            if column.comment:
                lines.append(
                    f"COMMENT ON COLUMN {target}.{quote_ident(column.name, dialect)} "
                    f"IS {literal(column.comment, dialect)};")
    return "\n".join(lines)


# ---- 数据 ------------------------------------------------------------------

def _row_values(row: dict, columns: list[str], dialect: str) -> str:
    return "(" + ", ".join(literal(row.get(column), dialect) for column in columns) + ")"


def build_data(table: ExportTable, dialect: str, syntax: str) -> str:
    """syntax: insert / upsert。upsert 需要业务键（或主键）且都在数据列内。"""
    if not table.rows:
        return "-- （无数据行）"
    target = qualified(table.schema, table.table, dialect)
    columns = table.data_columns
    column_list = ", ".join(quote_ident(column, dialect) for column in columns)
    keys = [key for key in (table.business_keys or table.primary_keys) if key in columns]
    if syntax == "upsert" and not keys:
        raise ExportError(f"表 {table.table} 没有业务键，无法生成 UPSERT")
    statements: list[str] = []
    batch_size = 100 if (dialect == DAMENG and syntax == "upsert") else 500
    for start in range(0, len(table.rows), batch_size):
        batch = table.rows[start:start + batch_size]
        if syntax == "insert":
            values = ",\n".join(_row_values(row, columns, dialect) for row in batch)
            statements.append(f"INSERT INTO {target} ({column_list}) VALUES\n{values};")
        elif dialect == POSTGRES:
            values = ",\n".join(_row_values(row, columns, dialect) for row in batch)
            updates = [column for column in columns if column not in keys]
            conflict = ", ".join(quote_ident(key, dialect) for key in keys)
            if updates:
                assignments = ", ".join(
                    f"{quote_ident(column, dialect)} = EXCLUDED.{quote_ident(column, dialect)}"
                    for column in updates)
                action = f"DO UPDATE SET {assignments}"
            else:
                action = "DO NOTHING"
            statements.append(
                f"INSERT INTO {target} ({column_list}) VALUES\n{values}\n"
                f"ON CONFLICT ({conflict}) {action};")
        elif dialect == MYSQL:
            values = ",\n".join(_row_values(row, columns, dialect) for row in batch)
            updates = [column for column in columns if column not in keys]
            if updates:
                assignments = ", ".join(
                    f"{quote_ident(column, dialect)} = VALUES({quote_ident(column, dialect)})"
                    for column in updates)
                statements.append(
                    f"INSERT INTO {target} ({column_list}) VALUES\n{values}\n"
                    f"ON DUPLICATE KEY UPDATE {assignments};")
            else:
                statements.append(
                    f"INSERT IGNORE INTO {target} ({column_list}) VALUES\n{values};")
        else:  # 达梦 MERGE
            selects = "\nUNION ALL\n".join(
                "SELECT " + ", ".join(
                    f"{literal(row.get(column), dialect)} AS {quote_ident(column, dialect)}"
                    for column in columns) + " FROM DUAL"
                for row in batch)
            on_clause = " AND ".join(
                f"t.{quote_ident(key, dialect)} = s.{quote_ident(key, dialect)}" for key in keys)
            updates = [column for column in columns if column not in keys]
            matched = ""
            if updates:
                assignments = ", ".join(
                    f"t.{quote_ident(column, dialect)} = s.{quote_ident(column, dialect)}"
                    for column in updates)
                matched = f"\nWHEN MATCHED THEN UPDATE SET {assignments}"
            insert_values = ", ".join(f"s.{quote_ident(column, dialect)}" for column in columns)
            statements.append(
                f"MERGE INTO {target} t\nUSING (\n{selects}\n) s\nON ({on_clause}){matched}\n"
                f"WHEN NOT MATCHED THEN INSERT ({column_list}) VALUES ({insert_values});")
    return "\n".join(statements)


def build_script(tables: list[ExportTable], dialect: str, content: str, syntax: str,
                 create_mode: str, transaction: bool, source_dialect: str,
                 header_lines: list[str]) -> str:
    """content: both / ddl / data。"""
    parts: list[str] = ["-- " + line for line in header_lines]
    if transaction:
        parts.append("BEGIN;")
        if dialect == MYSQL:
            parts.append("-- 注意：MySQL 的 DDL 会隐式提交，事务只覆盖数据语句。")
    for table in tables:
        label = f"{table.schema}.{table.table}" if table.schema else table.table
        parts.append(f"\n-- ===== {label}（记录 {', '.join('#' + str(i) for i in table.import_ids)}，"
                     f"{len(table.rows)} 行，DDL 来源："
                     f"{'源库真实结构' if table.ddl_source == 'live' else '按数据推断'}）=====")
        if content in {"both", "ddl"}:
            parts.append(build_ddl(table, dialect, create_mode, source_dialect))
        if content in {"both", "data"}:
            parts.append(build_data(table, dialect, syntax))
    if transaction:
        parts.append("\nCOMMIT;")
    return "\n".join(parts) + "\n"
