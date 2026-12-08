"""Assemble the health score for a user from SQL aggregates."""

import datetime as dt
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.health_score import score_health
from app.models import Account, Category, Transaction, User
from app.schemas.health_score import (
    DataQuality,
    HealthScoreResponse,
    Period,
    ScoreComponent,
)
from app.services.category_access import visible_categories

TRANSFER_ROOT = "Savings & Transfers"
DISCRETIONARY_NAMES = {"Entertainment", "Shopping", "Restaurants"}
CENT = Decimal("0.01")
RATIO = Decimal("0.0001")


def _global_names(category_id: int | None, cats: dict[int, Category]) -> set[str]:
    """Names of the category and its ancestors that are global defaults."""
    names: set[str] = set()
    seen: set[int] = set()
    while category_id is not None and category_id in cats and category_id not in seen:
        seen.add(category_id)
        cat = cats[category_id]
        if cat.user_id is None:
            names.add(cat.name)
        category_id = cat.parent_id
    return names


async def compute_health_score(
    db: AsyncSession,
    user: User,
    *,
    account_id: int | None,
    date_from: dt.date,
    date_to: dt.date,
) -> HealthScoreResponse:
    is_positive = Transaction.amount > 0
    stmt = (
        select(Transaction.category_id, is_positive, func.sum(Transaction.amount), func.count())
        .join(Account, Account.id == Transaction.account_id)
        .where(
            Account.user_id == user.id,
            Transaction.date >= date_from,
            Transaction.date <= date_to,
        )
        .group_by(Transaction.category_id, is_positive)
    )
    if account_id is not None:
        stmt = stmt.where(Transaction.account_id == account_id)
    rows = (await db.execute(stmt)).all()

    cats = await visible_categories(db, user)
    income = expenses = discretionary = transfers = uncategorized = Decimal(0)
    count = 0
    for category_id, positive, total, n in rows:
        count += n
        total = Decimal(total)
        names = _global_names(category_id, cats)
        if TRANSFER_ROOT in names:
            transfers += abs(total)
        elif positive:
            income += total
        else:
            expenses += -total
            if names & DISCRETIONARY_NAMES:
                discretionary += -total
            if category_id is None:
                uncategorized += -total

    result = score_health(income, expenses, discretionary, count)
    return HealthScoreResponse(
        period=Period(date_from=date_from, date_to=date_to),
        score=result.score,
        label=result.label,
        reason=result.reason,
        income=income.quantize(CENT),
        expenses=expenses.quantize(CENT),
        transfers=transfers.quantize(CENT),
        components=[
            ScoreComponent(
                name=c.name,
                value=c.value.quantize(RATIO),
                points=c.points.quantize(Decimal("0.1")),
                max_points=c.max_points,
            )
            for c in result.components
        ],
        data_quality=DataQuality(
            transaction_count=count,
            uncategorized_expense_share=(
                uncategorized / expenses if expenses else Decimal(0)
            ).quantize(RATIO),
        ),
    )
