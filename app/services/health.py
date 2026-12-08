"""Assemble the health score for a user from SQL aggregates."""

import datetime as dt
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.health_score import score_health
from app.models import User
from app.schemas.common import Period
from app.schemas.health_score import DataQuality, HealthScoreResponse, ScoreComponent
from app.services.cashflow import fetch_flows, global_names, is_discretionary, is_transfer
from app.services.category_access import visible_categories

CENT = Decimal("0.01")
RATIO = Decimal("0.0001")


async def compute_health_score(
    db: AsyncSession,
    user: User,
    *,
    account_id: int | None,
    date_from: dt.date,
    date_to: dt.date,
) -> HealthScoreResponse:
    flows = await fetch_flows(db, user, account_id=account_id, date_from=date_from, date_to=date_to)
    cats = await visible_categories(db, user)
    income = expenses = discretionary = transfers = uncategorized = Decimal(0)
    count = 0
    for flow in flows:
        count += flow.count
        names = global_names(flow.category_id, cats)
        if is_transfer(names):
            transfers += abs(flow.total)
        elif flow.positive:
            income += flow.total
        else:
            expenses += -flow.total
            if is_discretionary(names):
                discretionary += -flow.total
            if flow.category_id is None:
                uncategorized += -flow.total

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
