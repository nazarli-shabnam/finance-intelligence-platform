"""record who assigned a transaction's category

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-08

Anything categorized before rules existed was set by hand, so it is backfilled as 'manual'.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("category_source", sa.String(length=10), nullable=True))
    op.execute("UPDATE transactions SET category_source = 'manual' WHERE category_id IS NOT NULL")


def downgrade() -> None:
    op.drop_column("transactions", "category_source")
