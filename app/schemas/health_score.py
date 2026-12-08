"""Schemas for the health score endpoint."""

import datetime as dt
from decimal import Decimal

from pydantic import BaseModel


class Period(BaseModel):
    date_from: dt.date
    date_to: dt.date


class ScoreComponent(BaseModel):
    name: str
    value: Decimal  # measured ratio, e.g. 0.15 = 15%
    points: Decimal
    max_points: int


class DataQuality(BaseModel):
    transaction_count: int
    uncategorized_expense_share: Decimal


class HealthScoreResponse(BaseModel):
    period: Period
    score: int | None
    label: str
    reason: str | None
    income: Decimal
    expenses: Decimal
    transfers: Decimal  # money moved in or out of "Savings & Transfers", excluded from the score
    components: list[ScoreComponent]
    data_quality: DataQuality
