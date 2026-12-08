"""Spending insight endpoints (read-only aggregates over the caller's transactions)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_period, require_owned_account
from app.database import get_db
from app.models import User
from app.schemas.common import Period
from app.schemas.insights import MonthlySummary, SpendingByCategory
from app.services import insights

router = APIRouter()


@router.get("/spending-by-category", response_model=SpendingByCategory)
async def spending_by_category(
    period: Annotated[Period, Depends(get_period)],
    account_id: Annotated[int | None, Query()] = None,
    group_by: Annotated[Literal["parent", "category"], Query()] = "parent",
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> SpendingByCategory:
    """Where the money went in a period (default: last 90 days), compared with the one before.

    Transfers are excluded. `group_by=parent` rolls subcategories up into their top-level
    category.
    """
    await require_owned_account(db, user, account_id)
    return await insights.spending_by_category(
        db, user, account_id=account_id, period=period, group_by=group_by
    )


@router.get("/monthly", response_model=MonthlySummary)
async def monthly(
    months: Annotated[int, Query(ge=1, le=24)] = 12,
    account_id: Annotated[int | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> MonthlySummary:
    """Income, expenses, net and savings rate for each of the last `months` calendar months."""
    await require_owned_account(db, user, account_id)
    return await insights.monthly_summary(db, user, account_id=account_id, months=months)
