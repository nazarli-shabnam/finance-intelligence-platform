"""Importing parsed rows into an account: de-duplication, categorization and insertion."""

import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.models import CategorySource, Transaction, User
from app.services import categorization
from app.utils.csv_parser import ParsedRow

INSERT_CHUNK = 1000

Key = tuple[object, Decimal, str]  # (date, amount, description)


@dataclass
class ImportOutcome:
    imported: int = 0
    skipped_duplicates: int = 0
    categorized: int = 0
    categorization_truncated: bool = False


def _key(row: ParsedRow) -> Key:
    return (row.date, row.amount, row.description)


async def _existing_counts(
    db: AsyncSession, account_id: int, rows: Sequence[ParsedRow]
) -> Counter[Key]:
    """How many identical transactions the account already has, for the file's date range."""
    dates = [r.date for r in rows]
    stmt = (
        select(Transaction.date, Transaction.amount, Transaction.description, func.count())
        .where(
            Transaction.account_id == account_id,
            Transaction.date >= min(dates),
            Transaction.date <= max(dates),
        )
        .group_by(Transaction.date, Transaction.amount, Transaction.description)
    )
    return Counter({(d, a, desc): n for d, a, desc, n in (await db.execute(stmt)).all()})


async def import_rows(
    db: AsyncSession,
    user: User,
    account_id: int,
    rows: Sequence[ParsedRow],
    *,
    dedupe: bool = True,
    dry_run: bool = False,
    metadata: dict[str, str] | None = None,
) -> ImportOutcome:
    """Insert `rows` into the (already ownership-checked) account.

    With `dedupe`, a row is skipped for as long as the account already holds an identical
    (date, amount, description) transaction not yet "used up", so re-importing a file adds
    nothing while genuine repeats within one file are all kept. Rows are categorized with the
    user's active rules before insertion. Nothing is written on `dry_run`.
    """
    outcome = ImportOutcome()
    if not rows:
        return outcome

    remaining = await _existing_counts(db, account_id, rows) if dedupe else Counter()
    kept: list[ParsedRow] = []
    for row in rows:
        key = _key(row)
        if remaining[key] > 0:
            remaining[key] -= 1
            outcome.skipped_duplicates += 1
        else:
            kept.append(row)

    rules = await categorization.active_rules(db, user)
    category_for: dict[int, int] = {}
    if rules and kept:
        deadline = time.monotonic() + categorization.BULK_TIME_BUDGET_SECONDS
        matches, _examined, finished = await run_in_threadpool(
            categorization.match_rows,
            rules,
            [(i, r.description, r.amount, None) for i, r in enumerate(kept)],
            deadline,
        )
        category_for = {m.txn_id: m.category_id for m in matches}
        outcome.categorization_truncated = not finished

    outcome.imported = len(kept)
    outcome.categorized = len(category_for)
    if dry_run:
        return outcome

    for start in range(0, len(kept), INSERT_CHUNK):
        db.add_all(
            Transaction(
                account_id=account_id,
                amount=row.amount,
                description=row.description,
                date=row.date,
                is_income=row.amount > 0,
                category_id=category_for.get(i),
                category_source=CategorySource.RULE if i in category_for else None,
                extra=dict(metadata) if metadata else None,
            )
            for i, row in enumerate(kept[start : start + INSERT_CHUNK], start=start)
        )
        await db.flush()
    await db.commit()
    return outcome
