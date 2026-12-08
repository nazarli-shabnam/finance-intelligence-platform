"""Financial health score: a transparent 0-100 formula. Pure: no database.

Two factors:
  * savings rate (70 points): (income - expenses) / income; 0 points at <= 0, full at >= 20%.
  * discretionary share (30 points): share of expenses on discretionary categories; full points
    at <= 30%, none at >= 60%.
"""

from dataclasses import dataclass
from decimal import Decimal

SAVINGS_MAX_POINTS = 70
SAVINGS_TARGET_RATE = Decimal("0.20")
DISCRETIONARY_MAX_POINTS = 30
DISCRETIONARY_FULL_SHARE = Decimal("0.30")
DISCRETIONARY_ZERO_SHARE = Decimal("0.60")
MIN_TRANSACTIONS = 5

# (exclusive upper bound, label), checked in order
LABELS = ((40, "poor"), (60, "fair"), (80, "good"))
TOP_LABEL = "excellent"
INSUFFICIENT = "insufficient_data"


@dataclass(frozen=True)
class Component:
    name: str
    value: Decimal  # the measured ratio, e.g. 0.15 for a 15% savings rate
    points: Decimal
    max_points: int


@dataclass(frozen=True)
class Score:
    score: int | None
    label: str
    components: list[Component]
    reason: str | None = None


def _label(score: int) -> str:
    for bound, label in LABELS:
        if score < bound:
            return label
    return TOP_LABEL


def _linear(value: Decimal, zero_at: Decimal, full_at: Decimal, max_points: int) -> Decimal:
    """Points rising (or falling) linearly from 0 at `zero_at` to `max_points` at `full_at`."""
    fraction = (value - zero_at) / (full_at - zero_at)
    return Decimal(max_points) * min(Decimal(1), max(Decimal(0), fraction))


def score_health(
    income: Decimal, expenses: Decimal, discretionary: Decimal, transaction_count: int
) -> Score:
    """`income`, `expenses` and `discretionary` are non-negative totals for the same period."""
    if transaction_count < MIN_TRANSACTIONS:
        return Score(None, INSUFFICIENT, [], f"At least {MIN_TRANSACTIONS} transactions are needed")
    if income <= 0:
        return Score(None, INSUFFICIENT, [], "No income in this period")

    savings_rate = (income - expenses) / income
    share = discretionary / expenses if expenses > 0 else Decimal(0)
    components = [
        Component(
            "savings_rate",
            savings_rate,
            _linear(savings_rate, Decimal(0), SAVINGS_TARGET_RATE, SAVINGS_MAX_POINTS),
            SAVINGS_MAX_POINTS,
        ),
        Component(
            "discretionary_share",
            share,
            _linear(
                share, DISCRETIONARY_ZERO_SHARE, DISCRETIONARY_FULL_SHARE, DISCRETIONARY_MAX_POINTS
            ),
            DISCRETIONARY_MAX_POINTS,
        ),
    ]
    score = int(sum((c.points for c in components), Decimal(0)).to_integral_value())
    return Score(score, _label(score), components)
