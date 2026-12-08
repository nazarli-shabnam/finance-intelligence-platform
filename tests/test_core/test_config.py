"""Settings validation."""

import pytest
from pydantic import ValidationError

from app.config import Settings


def test_short_or_placeholder_secret_keys_are_rejected() -> None:
    for weak in ("change-me", "short", "x" * 31):
        with pytest.raises(ValidationError, match="at least 32"):
            Settings(SECRET_KEY=weak)


def test_a_long_secret_key_is_accepted() -> None:
    assert Settings(SECRET_KEY="x" * 32).SECRET_KEY == "x" * 32
