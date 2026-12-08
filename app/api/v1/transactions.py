"""Transaction endpoints (scoped to the authenticated user through their accounts)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy import Select, asc, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.exceptions import NotFoundError
from app.database import get_db
from app.models import Account, Transaction, User
from app.schemas.transaction import (
    TransactionCreate,
    TransactionFilters,
    TransactionPage,
    TransactionRead,
    TransactionUpdate,
)
from app.services.category_access import get_visible_category

router = APIRouter()

SORT_COLUMNS = {
    "date": Transaction.date,
    "amount": Transaction.amount,
    "created_at": Transaction.created_at,
}


def _read(txn: Transaction) -> TransactionRead:
    return TransactionRead(
        id=txn.id,
        account_id=txn.account_id,
        amount=txn.amount,
        description=txn.description,
        date=txn.date,
        category_id=txn.category_id,
        is_income=txn.is_income,
        metadata=txn.extra,
        created_at=txn.created_at,
        updated_at=txn.updated_at,
    )


def _owned(user: User) -> Select[tuple[Transaction]]:
    """All transactions in the user's accounts."""
    return (
        select(Transaction)
        .join(Account, Account.id == Transaction.account_id)
        .where(Account.user_id == user.id)
    )


async def _check_account(db: AsyncSession, account_id: int, user: User) -> None:
    owned = await db.scalar(
        select(Account.id).where(Account.id == account_id, Account.user_id == user.id)
    )
    if owned is None:
        raise NotFoundError("Account", str(account_id))


async def _get_owned(db: AsyncSession, transaction_id: int, user: User) -> Transaction:
    txn = await db.scalar(_owned(user).where(Transaction.id == transaction_id))
    if txn is None:
        raise NotFoundError("Transaction", str(transaction_id))
    return txn


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _apply_filters(
    stmt: Select[tuple[Transaction]], f: TransactionFilters
) -> Select[tuple[Transaction]]:
    if f.account_id is not None:
        stmt = stmt.where(Transaction.account_id == f.account_id)
    if f.category_id is not None:
        stmt = stmt.where(Transaction.category_id == f.category_id)
    if f.uncategorized:
        stmt = stmt.where(Transaction.category_id.is_(None))
    if f.is_income is not None:
        stmt = stmt.where(Transaction.is_income == f.is_income)
    if f.date_from is not None:
        stmt = stmt.where(Transaction.date >= f.date_from)
    if f.date_to is not None:
        stmt = stmt.where(Transaction.date <= f.date_to)
    if f.min_amount is not None:
        stmt = stmt.where(Transaction.amount >= f.min_amount)
    if f.max_amount is not None:
        stmt = stmt.where(Transaction.amount <= f.max_amount)
    if f.q is not None:
        stmt = stmt.where(Transaction.description.ilike(f"%{_escape_like(f.q)}%", escape="\\"))
    return stmt


@router.post("", response_model=TransactionRead, status_code=status.HTTP_201_CREATED)
async def create_transaction(
    payload: TransactionCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TransactionRead:
    await _check_account(db, payload.account_id, user)
    if payload.category_id is not None:
        await get_visible_category(db, payload.category_id, user)
    txn = Transaction(
        account_id=payload.account_id,
        amount=payload.amount,
        description=payload.description,
        date=payload.date,
        category_id=payload.category_id,
        is_income=payload.amount > 0,
        extra=payload.metadata,
    )
    db.add(txn)
    await db.commit()
    await db.refresh(txn)
    return _read(txn)


@router.get("", response_model=TransactionPage)
async def list_transactions(
    filters: Annotated[TransactionFilters, Query()],
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TransactionPage:
    stmt = _apply_filters(_owned(user), filters)
    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
    direction = asc if filters.order == "asc" else desc
    page = await db.scalars(
        stmt.order_by(direction(SORT_COLUMNS[filters.sort_by]), direction(Transaction.id))
        .limit(filters.limit)
        .offset(filters.offset)
    )
    return TransactionPage(
        items=[_read(t) for t in page],
        total=total or 0,
        limit=filters.limit,
        offset=filters.offset,
    )


@router.get("/{transaction_id}", response_model=TransactionRead)
async def get_transaction(
    transaction_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TransactionRead:
    return _read(await _get_owned(db, transaction_id, user))


@router.patch("/{transaction_id}", response_model=TransactionRead)
async def update_transaction(
    transaction_id: int,
    payload: TransactionUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> TransactionRead:
    txn = await _get_owned(db, transaction_id, user)
    changes = payload.model_dump(exclude_unset=True)
    if "account_id" in changes:
        await _check_account(db, changes["account_id"], user)
    if changes.get("category_id") is not None:
        await get_visible_category(db, changes["category_id"], user)
    if "amount" in changes:
        txn.is_income = changes["amount"] > 0
    if "metadata" in changes:
        txn.extra = changes.pop("metadata")
    for field, value in changes.items():
        setattr(txn, field, value)
    await db.commit()
    await db.refresh(txn)
    return _read(txn)


@router.delete("/{transaction_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_transaction(
    transaction_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    txn = await _get_owned(db, transaction_id, user)
    await db.delete(txn)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
