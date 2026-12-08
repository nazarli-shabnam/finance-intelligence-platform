"""Account endpoints (all scoped to the authenticated user)."""

from decimal import Decimal

from fastapi import APIRouter, Depends, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.exceptions import NotFoundError
from app.database import get_db
from app.models import Account, Transaction, User
from app.schemas.account import AccountCreate, AccountRead, AccountUpdate

router = APIRouter()


def _to_read(account: Account, balance: Decimal) -> AccountRead:
    return AccountRead.model_validate(account).model_copy(
        update={"balance": balance.quantize(Decimal("0.01"))}
    )


async def _balance(db: AsyncSession, account_id: int) -> Decimal:
    total = await db.scalar(
        select(func.coalesce(func.sum(Transaction.amount), 0)).where(
            Transaction.account_id == account_id
        )
    )
    return Decimal(total or 0)


async def _get_owned(db: AsyncSession, account_id: int, user: User) -> Account:
    """Fetch the user's account; other users' accounts look like they don't exist."""
    account = await db.scalar(
        select(Account).where(Account.id == account_id, Account.user_id == user.id)
    )
    if account is None:
        raise NotFoundError("Account", str(account_id))
    return account


@router.post("", response_model=AccountRead, status_code=status.HTTP_201_CREATED)
async def create_account(
    payload: AccountCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AccountRead:
    account = Account(user_id=user.id, **payload.model_dump())
    db.add(account)
    await db.commit()
    await db.refresh(account)
    return _to_read(account, Decimal("0.00"))


@router.get("", response_model=list[AccountRead])
async def list_accounts(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> list[AccountRead]:
    rows = await db.execute(
        select(Account, func.coalesce(func.sum(Transaction.amount), 0))
        .outerjoin(Transaction, Transaction.account_id == Account.id)
        .where(Account.user_id == user.id)
        .group_by(Account.id)
        .order_by(Account.id)
    )
    return [_to_read(account, Decimal(total)) for account, total in rows.all()]


@router.get("/{account_id}", response_model=AccountRead)
async def get_account(
    account_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AccountRead:
    account = await _get_owned(db, account_id, user)
    return _to_read(account, await _balance(db, account.id))


@router.patch("/{account_id}", response_model=AccountRead)
async def update_account(
    account_id: int,
    payload: AccountUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> AccountRead:
    account = await _get_owned(db, account_id, user)
    for field, value in payload.model_dump(exclude_unset=True, exclude_none=True).items():
        setattr(account, field, value)
    await db.commit()
    await db.refresh(account)
    return _to_read(account, await _balance(db, account.id))


@router.delete("/{account_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    account_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """Delete an account and, by cascade, all of its transactions."""
    account = await _get_owned(db, account_id, user)
    await db.delete(account)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
