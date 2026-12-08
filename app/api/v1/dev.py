"""Development-only helpers. Every route 404s unless ENVIRONMENT is "development"."""

import datetime as dt

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.config import settings
from app.core.exceptions import NotFoundError
from app.database import get_db
from app.models import Account, User
from app.schemas.importing import ImportResult, MockDataRequest
from app.services.importing import import_rows
from app.utils.mock_data import generate_transactions


def require_development() -> None:
    if settings.ENVIRONMENT != "development":
        raise NotFoundError("Resource", "dev")


router = APIRouter(dependencies=[Depends(require_development)])


@router.post("/mock-data", response_model=ImportResult)
async def create_mock_data(
    payload: MockDataRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportResult:
    """Fill one of your accounts with fake transactions from the last six months."""
    owned = await db.scalar(
        select(Account.id).where(Account.id == payload.account_id, Account.user_id == user.id)
    )
    if owned is None:
        raise NotFoundError("Account", str(payload.account_id))
    end = dt.datetime.now(dt.UTC).date()
    rows = generate_transactions(payload.count, end - dt.timedelta(days=180), end)
    outcome = await import_rows(
        db, user, payload.account_id, rows, dedupe=False, metadata={"source": "mock"}
    )
    return ImportResult(
        total_rows=len(rows),
        imported=outcome.imported,
        skipped_duplicates=0,
        categorized=outcome.categorized,
        error_count=0,
        errors=[],
        dry_run=False,
        categorization_truncated=outcome.categorization_truncated,
    )
