"""Health score formula tests (pure)."""

from decimal import Decimal

import pytest

from app.core.health_score import INSUFFICIENT, score_health

D = Decimal


def score(income: str, expenses: str, discretionary: str = "0", count: int = 10):  # type: ignore[no-untyped-def]
    return score_health(D(income), D(expenses), D(discretionary), count)


def points(result, name: str) -> Decimal:  # type: ignore[no-untyped-def]
    return next(c.points for c in result.components if c.name == name)


def test_perfect_score() -> None:
    result = score("1000", "700", "100")  # 30% saved, 14% discretionary
    assert (result.score, result.label) == (100, "excellent")


def test_savings_rate_scales_linearly_up_to_the_target() -> None:
    assert points(score("1000", "1000"), "savings_rate") == 0
    assert points(score("1000", "1100"), "savings_rate") == 0  # overspending never goes negative
    assert points(score("1000", "900"), "savings_rate") == D(35)  # 10% is half of the 20% target
    assert points(score("1000", "800"), "savings_rate") == D(70)
    assert points(score("1000", "100"), "savings_rate") == D(70)


@pytest.mark.parametrize(
    ("share", "expected"), [("0", 30), ("0.30", 30), ("0.45", 15), ("0.60", 0), ("1", 0)]
)
def test_discretionary_share_points(share: str, expected: int) -> None:
    result = score("1000", "500", str(D("500") * D(share)))
    assert points(result, "discretionary_share") == D(expected)


def test_no_expenses_gets_full_discretionary_points() -> None:
    result = score("1000", "0")
    assert (result.score, points(result, "discretionary_share")) == (100, D(30))


def test_break_even_with_no_discretionary_spending_is_poor() -> None:
    result = score("1000", "1000", "0")  # 0 savings points + 30 discretionary points
    assert (result.score, result.label) == (30, "poor")


def test_label_boundaries() -> None:
    # savings only, discretionary share fixed at 100% so that it contributes 0
    def at(points_wanted: int) -> str:
        rate = D(points_wanted) / D(70) * D("0.2")
        return score_health(D(1000), D(1000) * (1 - rate), D(1000) * (1 - rate), 10).label

    assert at(39) == "poor"
    assert at(40) == "fair"
    assert at(59) == "fair"
    assert at(60) == "good"
    assert at(70) == "good"


def test_insufficient_data() -> None:
    no_income = score("0", "500")
    assert (no_income.score, no_income.label, no_income.reason) == (
        None,
        INSUFFICIENT,
        "No income in this period",
    )
    few = score("1000", "500", count=4)
    assert few.score is None
    assert "5 transactions" in (few.reason or "")


def test_score_is_rounded_to_an_integer() -> None:
    result = score("1000", "913.5", "0")  # 8.65% saved = 30.275 + 30
    assert result.score == 60
