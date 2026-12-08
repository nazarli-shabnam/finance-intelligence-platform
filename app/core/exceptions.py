"""Custom exceptions."""

from fastapi import HTTPException, status


class FinanceException(HTTPException):
    """Base exception for finance platform."""

    pass


class NotFoundError(FinanceException):
    """Resource not found."""

    def __init__(self, resource: str, identifier: str):
        super().__init__(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"{resource} with id {identifier} not found",
        )


class UnauthorizedError(FinanceException):
    """Unauthorized access."""

    def __init__(self, detail: str = "Not authenticated"):
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
            headers={"WWW-Authenticate": "Bearer"},
        )


class ForbiddenError(FinanceException):
    """Forbidden access."""

    def __init__(self, detail: str = "Not enough permissions"):
        super().__init__(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=detail,
        )


class ValidationError(FinanceException):
    """Validation error."""

    def __init__(self, detail: str):
        super().__init__(
            status_code=422,  # Starlette renamed the constant across versions
            detail=detail,
        )
