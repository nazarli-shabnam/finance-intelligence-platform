"""Custom exception tests."""

from app.core.exceptions import ForbiddenError, NotFoundError, UnauthorizedError, ValidationError


def test_not_found() -> None:
    exc = NotFoundError("Account", "7")
    assert exc.status_code == 404
    assert exc.detail == "Account with id 7 not found"


def test_unauthorized_sets_www_authenticate() -> None:
    exc = UnauthorizedError()
    assert exc.status_code == 401
    assert exc.headers == {"WWW-Authenticate": "Bearer"}


def test_forbidden_and_validation_status_codes() -> None:
    assert ForbiddenError().status_code == 403
    assert ValidationError("bad").status_code == 422
