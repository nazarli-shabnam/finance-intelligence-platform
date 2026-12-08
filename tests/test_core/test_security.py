"""Security helper tests."""

from datetime import timedelta

from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    get_password_hash,
    verify_password,
)


def test_password_hash_roundtrip() -> None:
    hashed = get_password_hash("s3cret-pass")
    assert hashed != "s3cret-pass"
    assert verify_password("s3cret-pass", hashed)
    assert not verify_password("other", hashed)


def test_access_and_refresh_token_types() -> None:
    access = decode_token(create_access_token({"sub": "1"}))
    refresh = decode_token(create_refresh_token({"sub": "1"}))
    assert access is not None
    assert refresh is not None
    assert access["type"] == "access"
    assert refresh["type"] == "refresh"


def test_tampered_token_rejected() -> None:
    token = create_access_token({"sub": "1"})
    assert decode_token(token[:-2] + "xx") is None


def test_expired_token_rejected() -> None:
    assert decode_token(create_access_token({"sub": "1"}, timedelta(seconds=-5))) is None
