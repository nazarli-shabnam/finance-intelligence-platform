"""Transaction endpoints (scoped to the authenticated user through their accounts)."""

from typing import Annotated, Literal

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse
from sqlalchemy import Select, asc, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import get_current_user
from app.core.exceptions import NotFoundError
from app.core.rules import first_match
from app.database import get_db
from app.models import Account, CategorySource, Transaction, User
from app.schemas.importing import ImportResult, ImportRowError
from app.schemas.transaction import (
    CategorizeChange,
    CategorizeRequest,
    CategorizeResponse,
    TransactionCreate,
    TransactionFilters,
    TransactionPage,
    TransactionRead,
    TransactionUpdate,
)
from app.services.categorization import active_rules, categorize_for_user
from app.services.category_access import get_visible_category
from app.services.importing import import_rows
from app.utils.csv_parser import CsvFormatError, parse_csv

router = APIRouter()

MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_REPORTED_ERRORS = 100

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
        category_source=txn.category_source,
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
    category_id, source = payload.category_id, None
    if category_id is not None:
        await get_visible_category(db, category_id, user)
        source = CategorySource.MANUAL
    else:
        rules = await active_rules(db, user)
        rule = await run_in_threadpool(first_match, rules, payload.description, payload.amount)
        if rule is not None:
            category_id, source = rule.category_id, CategorySource.RULE
    txn = Transaction(
        account_id=payload.account_id,
        amount=payload.amount,
        description=payload.description,
        date=payload.date,
        category_id=category_id,
        category_source=source,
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


@router.post("/import", response_model=ImportResult)
async def import_transactions(
    file: Annotated[UploadFile, File()],
    account_id: Annotated[int, Form()],
    date_format: Annotated[str | None, Form(max_length=40)] = None,
    invert_amounts: Annotated[bool, Form()] = False,
    on_error: Annotated[Literal["reject", "skip"], Form()] = "reject",
    dry_run: Annotated[bool, Form()] = False,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> ImportResult | JSONResponse:
    """Import a bank CSV into one of your accounts (see the README for the accepted format).

    With `on_error=reject` (default) nothing is imported if any row is invalid, and the response
    is a 422 carrying the full result. With `skip`, valid rows are imported. Rows already in the
    account are skipped, so uploading the same file twice is harmless.
    """
    await _check_account(db, account_id, user)
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, f"The file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    try:
        parsed = parse_csv(data, date_format=date_format, invert_amounts=invert_amounts)
    except CsvFormatError as exc:
        raise HTTPException(422, str(exc)) from None

    errors = [ImportRowError(row=e.row, message=e.message) for e in parsed.errors]
    reject = bool(errors) and on_error == "reject"
    outcome = await import_rows(
        db,
        user,
        account_id,
        [] if reject else parsed.rows,
        dry_run=dry_run,
        metadata={"source": "csv"},
    )
    result = ImportResult(
        total_rows=parsed.total_rows,
        imported=outcome.imported,
        skipped_duplicates=outcome.skipped_duplicates,
        categorized=outcome.categorized,
        error_count=len(errors),
        errors=errors[:MAX_REPORTED_ERRORS],
        dry_run=dry_run,
        categorization_truncated=outcome.categorization_truncated,
    )
    if reject:
        return JSONResponse(status_code=422, content=result.model_dump())
    return result


@router.post("/categorize", response_model=CategorizeResponse)
async def categorize_transactions(
    payload: CategorizeRequest,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CategorizeResponse:
    """Apply the user's rules to uncategorized transactions (see `CategorizeRequest`)."""
    if payload.account_id is not None:
        await _check_account(db, payload.account_id, user)
    result = await categorize_for_user(
        db,
        user,
        account_id=payload.account_id,
        date_from=payload.date_from,
        date_to=payload.date_to,
        include_rule_assigned=payload.include_rule_assigned,
        dry_run=payload.dry_run,
    )
    return CategorizeResponse(
        considered=result.considered,
        matched=result.matched,
        updated=result.updated,
        dry_run=payload.dry_run,
        truncated=result.truncated,
        sample=[
            CategorizeChange(transaction_id=t, category_id=c, rule_id=r)
            for t, c, r in result.sample
        ],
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
    if "category_id" in changes:
        if changes["category_id"] is not None:
            await get_visible_category(db, changes["category_id"], user)
        txn.category_source = CategorySource.MANUAL if changes["category_id"] else None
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
