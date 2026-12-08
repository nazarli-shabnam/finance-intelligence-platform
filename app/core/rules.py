"""Categorization rule matching. Pure functions: no database access.

First matching rule wins. Callers pass rules already ordered by priority (high first), then id.

- keyword: case-insensitive substring of the description
- regex:   case-insensitive search of the description (guarded by a match timeout)
- amount:  signed, inclusive range written ``min..max``; either side may be omitted
"""

import logging
import re
import time
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from typing import Protocol, TypeVar

import regex

from app.models.categorization_rule import PatternType

logger = logging.getLogger(__name__)

R = TypeVar("R", bound="RuleLike")

MAX_PATTERN_LENGTH = 200
REGEX_TIMEOUT_SECONDS = 0.05
# Upper bound on the time spent matching one description against a whole rule list.
FIRST_MATCH_BUDGET_SECONDS = 0.25

_NUMBER = r"-?\d+(?:\.\d+)?"
_RANGE = re.compile(rf"^\s*({_NUMBER})?\s*\.\.\s*({_NUMBER})?\s*$")


class RuleLike(Protocol):
    pattern_type: PatternType
    pattern_value: str


@lru_cache(maxsize=512)
def _compile(pattern: str) -> "regex.Pattern[str]":
    return regex.compile(pattern, regex.IGNORECASE)


@lru_cache(maxsize=512)
def _parse_range(value: str) -> tuple[Decimal | None, Decimal | None]:
    match = _RANGE.match(value)
    if match is None or (match.group(1) is None and match.group(2) is None):
        raise ValueError("amount patterns look like 'min..max', '..max' or 'min..'")
    try:
        low = Decimal(match.group(1)) if match.group(1) else None
        high = Decimal(match.group(2)) if match.group(2) else None
    except InvalidOperation:  # pragma: no cover - the regex already guarantees a number
        raise ValueError("invalid number in amount pattern") from None
    if low is not None and high is not None and low > high:
        raise ValueError("amount range minimum must not exceed the maximum")
    return low, high


def validate_pattern(pattern_type: PatternType, value: str) -> None:
    """Raise ValueError if the pattern is unusable for the given type."""
    if not value.strip():
        raise ValueError("pattern must not be empty")
    if len(value) > MAX_PATTERN_LENGTH:
        raise ValueError(f"pattern must be at most {MAX_PATTERN_LENGTH} characters")
    if pattern_type is PatternType.REGEX:
        try:
            _compile(value)
        except regex.error as exc:
            raise ValueError(f"invalid regular expression: {exc}") from None
    elif pattern_type is PatternType.AMOUNT:
        _parse_range(value)


def rule_matches(rule: RuleLike, description: str, amount: Decimal) -> bool:
    if rule.pattern_type is PatternType.KEYWORD:
        return rule.pattern_value.strip().lower() in description.lower()
    if rule.pattern_type is PatternType.REGEX:
        try:
            return (
                _compile(rule.pattern_value).search(description, timeout=REGEX_TIMEOUT_SECONDS)
                is not None
            )
        except TimeoutError:
            logger.warning("Regex rule timed out and was skipped: %r", rule.pattern_value)
            return False
    low, high = _parse_range(rule.pattern_value)
    return (low is None or amount >= low) and (high is None or amount <= high)


def first_match(rules: Iterable[R], description: str, amount: Decimal) -> R | None:
    deadline = time.monotonic() + FIRST_MATCH_BUDGET_SECONDS
    for rule in rules:
        if time.monotonic() > deadline:
            logger.warning("Rule matching budget exhausted; remaining rules skipped")
            return None
        if rule_matches(rule, description, amount):
            return rule
    return None
