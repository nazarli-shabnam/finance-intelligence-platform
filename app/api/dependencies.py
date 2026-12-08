"""Shared API dependencies."""

import datetime as dt
from typing import Annotated

from fastapi import Depends, Query
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError, UnauthorizedError, ValidationError
from app.core.security import decode_token
from app.database import get_db
from app.models import Account, User
from app.schemas.common import Period

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


async def get_user_from_token(token: str, token_type: str, db: AsyncSession) -> User:
    """Resolve an active user from a JWT of the expected type."""
    payload = decode_token(token)
    if payload is None or payload.get("type") != token_type:
        raise UnauthorizedError("Invalid or expired token")
    try:
        user_id = int(payload["sub"])
    except (KeyError, ValueError):
        raise UnauthorizedError("Invalid or expired token") from None
    user = await db.get(User, user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("Invalid or expired token")
    return user


async def get_current_user(
    token: str = Depends(oauth2_scheme), db: AsyncSession = Depends(get_db)
) -> User:
    """Authenticated, active user from an access token."""
    return await get_user_from_token(token, "access", db)


DEFAULT_WINDOW_DAYS = 90
MAX_WINDOW_DAYS = 366
EARLIEST_DATE = dt.date(1900, 1, 1)  # keeps the previous-period arithmetic far from date.min


async def get_period(
    date_from: Annotated[dt.date | None, Query()] = None,
    date_to: Annotated[dt.date | None, Query()] = None,
) -> Period:
    """The requested reporting window: the last 90 days by default, at most 366 days."""
    end = date_to or dt.datetime.now(dt.UTC).date()
    start = date_from or end - dt.timedelta(days=DEFAULT_WINDOW_DAYS - 1)
    if start > end:
        raise ValidationError("date_from must not be after date_to")
    if start < EARLIEST_DATE:
        raise ValidationError(f"date_from must not be before {EARLIEST_DATE.isoformat()}")
    if (end - start).days + 1 > MAX_WINDOW_DAYS:
        raise ValidationError(f"The period may span at most {MAX_WINDOW_DAYS} days")
    return Period(date_from=start, date_to=end)


async def require_owned_account(db: AsyncSession, user: User, account_id: int | None) -> None:
    """404 unless `account_id` is None or one of the user's accounts."""
    if account_id is None:
        return
    owned = await db.scalar(
        select(Account.id).where(Account.id == account_id, Account.user_id == user.id)
    )
    if owned is None:
        raise NotFoundError("Account", str(account_id))
