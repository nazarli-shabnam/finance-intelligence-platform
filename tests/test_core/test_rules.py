"""Pure rule-matching tests (no database)."""

import time
from dataclasses import dataclass
from decimal import Decimal

import pytest

from app.core.rules import first_match, rule_matches, validate_pattern
from app.models.categorization_rule import PatternType


@dataclass
class R:
    pattern_type: PatternType
    pattern_value: str
    name: str = ""


def kw(value: str, name: str = "") -> R:
    return R(PatternType.KEYWORD, value, name)


def rx(value: str, name: str = "") -> R:
    return R(PatternType.REGEX, value, name)


def amt(value: str, name: str = "") -> R:
    return R(PatternType.AMOUNT, value, name)


D = Decimal


def test_keyword_is_case_insensitive_substring() -> None:
    assert rule_matches(kw("coffee"), "Blue Bottle COFFEE #12", D("-4"))
    assert rule_matches(kw("  Coffee "), "morning coffee", D("-4"))
    assert not rule_matches(kw("tea"), "Blue Bottle Coffee", D("-4"))


def test_regex_search_is_case_insensitive() -> None:
    assert rule_matches(rx(r"^uber\s+(trip|eats)"), "UBER Trip 4471", D("-12"))
    assert not rule_matches(rx(r"^uber\s+(trip|eats)"), "Lyft ride", D("-12"))


@pytest.mark.parametrize(
    ("pattern", "amount", "expected"),
    [
        ("10..20", "10", True),  # inclusive lower
        ("10..20", "20", True),  # inclusive upper
        ("10..20", "20.01", False),
        ("10..20.50", "20.50", True),
        ("..-50", "-50", True),
        ("..-50", "-49.99", False),
        ("100..", "5000", True),
        ("100..", "99.99", False),
        ("-100..-10", "-55", True),
        ("-100..-10", "55", False),
        (" 1 .. 2 ", "1.5", True),
    ],
)
def test_amount_ranges(pattern: str, amount: str, expected: bool) -> None:
    assert rule_matches(amt(pattern), "x", D(amount)) is expected


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (PatternType.REGEX, "(unclosed"),
        (PatternType.REGEX, "x" * 201),
        (PatternType.KEYWORD, "   "),
        (PatternType.AMOUNT, "abc"),
        (PatternType.AMOUNT, ".."),
        (PatternType.AMOUNT, "20..10"),
        (PatternType.AMOUNT, "10"),
        (PatternType.AMOUNT, "1..2..3"),
    ],
)
def test_invalid_patterns_are_rejected(kind: PatternType, value: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        validate_pattern(kind, value)


@pytest.mark.parametrize(
    ("kind", "value"),
    [
        (PatternType.REGEX, r"coffee|tea"),
        (PatternType.KEYWORD, "coffee"),
        (PatternType.AMOUNT, "-10.5..100"),
    ],
)
def test_valid_patterns_are_accepted(kind: PatternType, value: str) -> None:
    validate_pattern(kind, value)


def test_first_match_wins_in_given_order() -> None:
    rules = [kw("coffee", "first"), kw("blue", "second")]
    match = first_match(rules, "Blue Bottle Coffee", D("-4"))
    assert match is not None
    assert match.name == "first"
    assert first_match([kw("zzz")], "Blue Bottle Coffee", D("-4")) is None


def test_catastrophic_regex_times_out_instead_of_hanging() -> None:
    evil = rx(r"(a+)+$")
    start = time.monotonic()
    assert rule_matches(evil, "a" * 400 + "!", D("-1")) is False
    assert time.monotonic() - start < 2


def test_first_match_stops_when_its_time_budget_is_spent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.core.rules.FIRST_MATCH_BUDGET_SECONDS", -1.0)
    assert first_match([kw("coffee")], "coffee", D("-1")) is None
