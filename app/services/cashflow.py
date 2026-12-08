"""Money flow aggregates shared by the health score and the insights endpoints.

One grouped SQL query returns sums per (category, sign[, month]); the helpers classify them with
the same rules everywhere so the numbers in different endpoints agree: positive amounts are
income, negative amounts are expenses, and anything under the global "Savings & Transfers"
category is a transfer and counts as neither. Refunds are not netted against spending.
"""

import datetime as dt
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Account, Category, Transaction, User

TRANSFER_ROOT = "Savings & Transfers"
DISCRETIONARY_NAMES = frozenset({"Entertainment", "Shopping", "Restaurants"})


@dataclass(frozen=True)
class Flow:
    category_id: int | None
    positive: bool
    total: Decimal  # signed sum of amounts
    count: int
    year: int | None = None
    month: int | None = None


def global_names(category_id: int | None, cats: dict[int, Category]) -> set[str]:
    """Names of the category and its ancestors that are global defaults."""
    names: set[str] = set()
    seen: set[int] = set()
    while category_id is not None and category_id in cats and category_id not in seen:
        seen.add(category_id)
        cat = cats[category_id]
        if cat.user_id is None:
            names.add(cat.name)
        category_id = cat.parent_id
    return names


def is_transfer(names: set[str]) -> bool:
    return TRANSFER_ROOT in names


def is_discretionary(names: set[str]) -> bool:
    return not names.isdisjoint(DISCRETIONARY_NAMES)


async def fetch_flows(
    db: AsyncSession,
    user: User,
    *,
    account_id: int | None,
    date_from: dt.date,
    date_to: dt.date,
    by_month: bool = False,
) -> list[Flow]:
    """Sums and counts of the user's transactions in the window, grouped in SQL."""
    positive = Transaction.amount > 0
    columns = [Transaction.category_id, positive]
    if by_month:
        columns += [extract("year", Transaction.date), extract("month", Transaction.date)]
    stmt = (
        select(*columns, func.sum(Transaction.amount), func.count())
        .join(Account, Account.id == Transaction.account_id)
        .where(
            Account.user_id == user.id,
            Transaction.date >= date_from,
            Transaction.date <= date_to,
        )
        .group_by(*columns)
    )
    if account_id is not None:
        stmt = stmt.where(Transaction.account_id == account_id)
    flows: list[Flow] = []
    for row in (await db.execute(stmt)).all():
        *keys, total, count = row
        year, month = (int(keys[2]), int(keys[3])) if by_month else (None, None)
        flows.append(Flow(keys[0], bool(keys[1]), Decimal(total), count, year, month))
    return flows
