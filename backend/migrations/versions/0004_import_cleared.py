"""导入记录清除已导入数据标记（imports.cleared_at / cleared_rows）。

Revision ID: 0004
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("imports", sa.Column("cleared_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("imports", sa.Column("cleared_rows", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("imports", "cleared_rows")
    op.drop_column("imports", "cleared_at")
