"""Spending insights computed from the shared SQL aggregates in `cashflow`."""

import calendar
import datetime as dt
from collections import defaultdict
from decimal import Decimal
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, User
from app.schemas.common import Period
from app.schemas.insights import CategorySpend, MonthlySummary, MonthSummary, SpendingByCategory
from app.services.cashflow import Flow, fetch_flows, global_names, is_transfer
from app.services.category_access import visible_categories

CENT = Decimal("0.01")
RATIO = Decimal("0.0001")
UNCATEGORIZED = "Uncategorized"


def _pct_change(current: Decimal, previous: Decimal) -> Decimal | None:
    if previous == 0:
        return None
    return ((current - previous) / previous).quantize(RATIO)


def _top_level(category_id: int, cats: dict[int, Category]) -> int:
    seen: set[int] = set()
    while category_id not in seen:
        seen.add(category_id)
        parent = cats[category_id].parent_id
        if parent is None or parent not in cats:
            break
        category_id = parent
    return category_id


def _spend_by_group(
    flows: list[Flow], cats: dict[int, Category], group_by: Literal["parent", "category"]
) -> dict[int | None, tuple[Decimal, int]]:
    """Expense total and transaction count per group key, transfers and income left out."""
    groups: dict[int | None, tuple[Decimal, int]] = defaultdict(lambda: (Decimal(0), 0))
    for flow in flows:
        if flow.positive or is_transfer(global_names(flow.category_id, cats)):
            continue
        key = flow.category_id
        if key is not None and key not in cats:
            key = None
        if key is not None and group_by == "parent":
            key = _top_level(key, cats)
        total, count = groups[key]
        groups[key] = (total - flow.total, count + flow.count)
    return groups


async def spending_by_category(
    db: AsyncSession,
    user: User,
    *,
    account_id: int | None,
    period: Period,
    group_by: Literal["parent", "category"],
) -> SpendingByCategory:
    length = (period.date_to - period.date_from).days + 1
    previous_to = period.date_from - dt.timedelta(days=1)
    previous = Period(date_from=previous_to - dt.timedelta(days=length - 1), date_to=previous_to)

    cats = await visible_categories(db, user)
    current = _spend_by_group(
        await fetch_flows(
            db, user, account_id=account_id, date_from=period.date_from, date_to=period.date_to
        ),
        cats,
        group_by,
    )
    before = _spend_by_group(
        await fetch_flows(
            db, user, account_id=account_id, date_from=previous.date_from, date_to=previous.date_to
        ),
        cats,
        group_by,
    )

    total = sum((t for t, _ in current.values()), Decimal(0))
    previous_total = sum((t for t, _ in before.values()), Decimal(0))
    rows = [
        CategorySpend(
            category_id=key,
            name=cats[key].name if key is not None else UNCATEGORIZED,
            total=amount.quantize(CENT),
            share=(amount / total).quantize(RATIO),
            transaction_count=count,
            previous_total=before.get(key, (Decimal(0), 0))[0].quantize(CENT),
            change_pct=_pct_change(amount, before.get(key, (Decimal(0), 0))[0]),
        )
        for key, (amount, count) in current.items()
    ]
    rows.sort(key=lambda r: (-r.total, r.name))
    return SpendingByCategory(
        period=period,
        previous_period=previous,
        total=total.quantize(CENT),
        previous_total=previous_total.quantize(CENT),
        change_pct=_pct_change(total, previous_total),
        categories=rows,
    )


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + delta
    return index // 12, index % 12 + 1


async def monthly_summary(
    db: AsyncSession, user: User, *, account_id: int | None, months: int
) -> MonthlySummary:
    today = dt.datetime.now(dt.UTC).date()
    start_year, start_month = _shift_month(today.year, today.month, -(months - 1))
    last_day = calendar.monthrange(today.year, today.month)[1]
    flows = await fetch_flows(
        db,
        user,
        account_id=account_id,
        date_from=dt.date(start_year, start_month, 1),
        date_to=dt.date(today.year, today.month, last_day),
        by_month=True,
    )
    cats = await visible_categories(db, user)
    income: dict[tuple[int, int], Decimal] = defaultdict(Decimal)
    expenses: dict[tuple[int, int], Decimal] = defaultdict(Decimal)
    for flow in flows:
        if flow.year is None or flow.month is None:  # pragma: no cover - by_month is always set
            continue
        if is_transfer(global_names(flow.category_id, cats)):
            continue
        if flow.positive:
            income[(flow.year, flow.month)] += flow.total
        else:
            expenses[(flow.year, flow.month)] -= flow.total

    summaries = []
    for offset in range(months):
        year, month = _shift_month(start_year, start_month, offset)
        earned, spent = income[(year, month)], expenses[(year, month)]
        summaries.append(
            MonthSummary(
                month=f"{year:04d}-{month:02d}",
                income=earned.quantize(CENT),
                expenses=spent.quantize(CENT),
                net=(earned - spent).quantize(CENT),
                savings_rate=((earned - spent) / earned).quantize(RATIO) if earned > 0 else None,
            )
        )
    return MonthlySummary(months=summaries)
