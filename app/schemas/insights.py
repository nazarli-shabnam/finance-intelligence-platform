"""Schemas for the insights endpoints."""

from decimal import Decimal

from pydantic import BaseModel

from app.schemas.common import Period


class CategorySpend(BaseModel):
    category_id: int | None  # None is the uncategorized bucket
    name: str
    total: Decimal
    share: Decimal  # of total spending in the period
    transaction_count: int
    previous_total: Decimal
    change_pct: Decimal | None  # vs the previous period; None when that was zero


class SpendingByCategory(BaseModel):
    period: Period
    previous_period: Period
    total: Decimal
    previous_total: Decimal
    change_pct: Decimal | None
    categories: list[CategorySpend]


class MonthSummary(BaseModel):
    month: str  # YYYY-MM
    income: Decimal
    expenses: Decimal
    net: Decimal
    savings_rate: Decimal | None  # None when there was no income


class MonthlySummary(BaseModel):
    months: list[MonthSummary]
