"""seed default categories

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-08

Inserts the global (user_id IS NULL) default category tree. The list lives here on
purpose: migrations must not import application code.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (name, color, children)
DEFAULTS: list[tuple[str, str, list[str]]] = [
    ("Income", "#2E7D32", ["Salary", "Other income"]),
    ("Food", "#EF6C00", ["Groceries", "Restaurants"]),
    ("Transport", "#1565C0", []),
    ("Bills & Utilities", "#6A1B9A", []),
    ("Housing", "#4E342E", []),
    ("Health", "#C62828", []),
    ("Entertainment", "#AD1457", []),
    ("Shopping", "#00838F", []),
    ("Savings & Transfers", "#558B2F", []),
    ("Uncategorized", "#757575", []),
]

categories = sa.table(
    "categories",
    sa.column("id", sa.Integer),
    sa.column("name", sa.String),
    sa.column("parent_id", sa.Integer),
    sa.column("user_id", sa.Integer),
    sa.column("color", sa.String),
)


def _global_id(bind: sa.Connection, name: str, parent_id: int | None) -> int | None:
    stmt = sa.select(categories.c.id).where(
        categories.c.user_id.is_(None),
        categories.c.name == name,
        (
            categories.c.parent_id.is_(None)
            if parent_id is None
            else categories.c.parent_id == parent_id
        ),
    )
    return bind.execute(stmt).scalar()


def upgrade() -> None:
    bind = op.get_bind()
    for name, color, children in DEFAULTS:
        parent_id = _global_id(bind, name, None)
        if parent_id is None:
            bind.execute(sa.insert(categories).values(name=name, color=color))
            parent_id = _global_id(bind, name, None)
        for child in children:
            if _global_id(bind, child, parent_id) is None:
                bind.execute(
                    sa.insert(categories).values(name=child, parent_id=parent_id, color=color)
                )


def downgrade() -> None:
    bind = op.get_bind()
    for name, _color, _children in DEFAULTS:
        parent_id = _global_id(bind, name, None)
        if parent_id is None:
            continue
        bind.execute(sa.delete(categories).where(categories.c.parent_id == parent_id))
        bind.execute(sa.delete(categories).where(categories.c.id == parent_id))
