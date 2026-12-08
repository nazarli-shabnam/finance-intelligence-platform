"""Financial health score endpoint."""

import datetime as dt
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.exceptions import NotFoundError, ValidationError
from app.database import get_db
from app.models import Account, User
from app.schemas.health_score import HealthScoreResponse
from app.services.health import compute_health_score

router = APIRouter()

DEFAULT_WINDOW_DAYS = 90
MAX_WINDOW_DAYS = 366


@router.get("", response_model=HealthScoreResponse)
async def get_health_score(
    account_id: Annotated[int | None, Query()] = None,
    date_from: Annotated[dt.date | None, Query()] = None,
    date_to: Annotated[dt.date | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> HealthScoreResponse:
    """Score your finances from 0 to 100 for a period (default: the last 90 days)."""
    end = date_to or dt.datetime.now(dt.UTC).date()
    start = date_from or end - dt.timedelta(days=DEFAULT_WINDOW_DAYS - 1)
    if start > end:
        raise ValidationError("date_from must not be after date_to")
    if (end - start).days + 1 > MAX_WINDOW_DAYS:
        raise ValidationError(f"The period may span at most {MAX_WINDOW_DAYS} days")
    if account_id is not None:
        owned = await db.scalar(
            select(Account.id).where(Account.id == account_id, Account.user_id == user.id)
        )
        if owned is None:
            raise NotFoundError("Account", str(account_id))
    return await compute_health_score(db, user, account_id=account_id, date_from=start, date_to=end)
