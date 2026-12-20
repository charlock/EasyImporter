"""请求与响应模型。"""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.entities import APPEND, DB_TYPES, STRATEGIES


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class PasswordChange(BaseModel):
    old_password: str
    new_password: str = Field(min_length=8, max_length=128)


class UserOut(BaseModel):
    id: int
    username: str
    role: str
    is_active: bool
    must_change_password: bool


class MeOut(UserOut):
    workspace_ids: list[int]
    csrf_token: str


class UserCreate(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=8, max_length=128)
    role: str = "importer"


class UserUpdate(BaseModel):
    role: str | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class WorkspaceIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""


class WorkspaceOut(BaseModel):
    id: int
    name: str
    description: str
    member_count: int = 0


class MembersIn(BaseModel):
    user_ids: list[int]


class DatasourceIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    db_type: str
    host: str
    port: int = Field(gt=0, lt=65536)
    database: str
    username: str
    password: str = ""
    options: dict = {}

    def check_type(self) -> None:
        if self.db_type not in DB_TYPES:
            raise ValueError("db_type")


class DatasourceOut(BaseModel):
    id: int
    name: str
    db_type: str
    host: str
    port: int
    database: str
    username: str
    options: dict


class ColumnOut(BaseModel):
    name: str
    type: str
    comment: str
    nullable: bool
    default: str | None
    is_primary_key: bool


class TableInfoOut(BaseModel):
    schema_name: str = Field(alias="schema")
    name: str

    model_config = {"populate_by_name": True}


class InferColumnIn(BaseModel):
    db_column: str
    samples: list[Any] = Field(default=[], max_length=200)


class InferRequest(BaseModel):
    target_schema: str = ""
    table_name: str | None = None
    columns: list[InferColumnIn] = Field(min_length=1)
    unique_keys: list[str] = []


class InferredColumnOut(BaseModel):
    db_column: str
    db_type: str
    nullable: bool


class InferResponse(BaseModel):
    columns: list[InferredColumnOut]
    ddl: str


class AutoCreateColumnIn(BaseModel):
    db_column: str
    db_type: str
    nullable: bool = True


class AutoCreateRequest(BaseModel):
    target_schema: str = ""
    target_table: str
    columns: list[AutoCreateColumnIn] = Field(min_length=1)
    unique_keys: list[str] = []
    strategy: str | None = None
    # 写入策略：UPSERT 时必须带业务键（unique_keys），否则建出的表没有唯一约束、
    # 后续保存模板会在 UNIQUE_KEY_REQUIRED 失败并留下一张孤表。老客户端不传时
    # 保持原行为（只按 unique_keys 建表），不追溯拦截。


class TableSchemaOut(BaseModel):
    schema_name: str = Field(alias="schema")
    table_name: str
    columns: list[ColumnOut]
    unique_keys: list[dict]
    engine: str

    model_config = {"populate_by_name": True}


class ColumnMapping(BaseModel):
    excel_path: list[str]
    db_column: str


class UnpivotGroup(BaseModel):
    dimension_value: str
    match_prefix: list[str]


class UnpivotMeasure(BaseModel):
    excel_leaf: str
    db_column: str


class Unpivot(BaseModel):
    dimension_column: str
    groups: list[UnpivotGroup]
    measures: list[UnpivotMeasure]
    skip_empty_measures: bool = True


class ConstantMapping(BaseModel):
    db_column: str
    value: str
    # 导入时输入：导入页要求用户逐文件填值（value 仅作默认值，可空）。
    require_input: bool = False


class Mapping(BaseModel):
    columns: list[ColumnMapping] = []
    unpivot: Unpivot | None = None
    constants: list[ConstantMapping] = []


class RuleOverride(BaseModel):
    db_column: str
    required: bool | None = None
    enum: list[str] | None = None
    pattern: str | None = None
    default: str | None = None
    max_length: int | None = None


class TemplateIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: str = ""
    datasource_id: int
    target_schema: str = ""
    target_table: str
    sheet: str = ""
    header_start_row: int = Field(ge=1, default=1)
    header_row_count: int = Field(ge=1, le=10, default=1)
    strategy: str = APPEND
    business_keys: list[str] = []
    scope_columns: list[str] = []
    mapping: Mapping = Mapping()
    rule_overrides: list[RuleOverride] = []

    def check_strategy(self) -> None:
        if self.strategy not in STRATEGIES:
            raise ValueError("strategy")


class TemplateOut(BaseModel):
    id: int
    workspace_id: int
    name: str
    description: str
    current_version: int
    is_archived: bool
    has_sample: bool = False
    sample_file_name: str | None = None
    datasource_id: int | None = None
    target_schema: str = ""
    target_table: str = ""
    sheet: str = ""
    header_start_row: int = 1
    header_row_count: int = 1
    strategy: str = APPEND
    business_keys: list[str] = []
    scope_columns: list[str] = []
    mapping: dict = {}
    rule_overrides: list[dict] = []


class SuggestRequest(BaseModel):
    datasource_id: int
    target_schema: str = ""
    target_table: str
    paths: list[list[str]]
    unpivot_leaf_mode: bool = False


class Suggestion(BaseModel):
    excel_path: list[str]
    db_column: str
    score: int
    reason: str


class SynonymGroupIn(BaseModel):
    terms: list[str] = Field(min_length=1)


class SynonymGroupOut(BaseModel):
    id: int
    terms: list[str]


class ImportMeta(BaseModel):
    template_id: int
    template_version: int
    row_count: int = Field(ge=0)


class ImportOut(BaseModel):
    id: int
    status: str
    template_id: int
    template_version: int
    operator: str = ""
    file_name: str = ""
    target_table: str = ""
    datasource_type: str = ""
    strategy: str = ""
    row_count: int = 0
    processed: int = 0
    inserted: int = 0
    updated: int = 0
    deleted: int = 0
    counts_exact: bool = True
    error_count: int = 0
    failure_code: str = ""
    failure_message: str = ""
    created_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    cleared_at: datetime | None = None
    cleared_rows: int = 0


class ImportLogOut(BaseModel):
    id: int
    ts: datetime
    level: str
    code: str
    params: dict
    message: str


class ImportErrorOut(BaseModel):
    id: int
    row_no: int
    column: str
    code: str
    params: dict


class PreviewScopeIn(BaseModel):
    template_id: int
    template_version: int
    scopes: list[dict]


class ResolveIn(BaseModel):
    outcome: str


class Page(BaseModel):
    items: list
    total: int
    page: int
    size: int


class ExportSqlIn(BaseModel):
    import_ids: list[int] = Field(min_length=1, max_length=100)
    dialect: str  # postgres / mysql / dameng
    content: str = "both"  # both / ddl / data
    syntax: str = "insert"  # insert / upsert
    create_mode: str = "if_not_exists"  # if_not_exists / drop / plain
    transaction: bool = True
    target_schema: str | None = None  # 覆盖目标 schema（批量时对所有表生效）
    target_table: str | None = None  # 覆盖目标表名（仅单条记录）
    preview: bool = False
    # 数据预览分页/过滤/排序（仅 preview 时用）：table 为 "schema.table"，
    # filter 为全列关键字，sort 为列名。
    preview_table: str = ""
    preview_page: int = Field(default=1, ge=1)
    preview_size: int = Field(default=20, ge=1, le=100)
    preview_filter: str = ""
    preview_sort: str = ""
    preview_desc: bool = False
