"""Financial health score endpoint."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, get_period, require_owned_account
from app.database import get_db
from app.models import User
from app.schemas.common import Period
from app.schemas.health_score import HealthScoreResponse
from app.services.health import compute_health_score

router = APIRouter()


@router.get("", response_model=HealthScoreResponse)
async def get_health_score(
    period: Annotated[Period, Depends(get_period)],
    account_id: Annotated[int | None, Query()] = None,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> HealthScoreResponse:
    """Score your finances from 0 to 100 for a period (default: the last 90 days)."""
    await require_owned_account(db, user, account_id)
    return await compute_health_score(
        db, user, account_id=account_id, date_from=period.date_from, date_to=period.date_to
    )
