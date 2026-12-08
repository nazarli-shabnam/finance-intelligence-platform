"""Applying categorization rules to a user's transactions."""

import datetime as dt
from dataclasses import dataclass, field

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rules import first_match
from app.models import Account, CategorizationRule, CategorySource, Transaction, User

CHUNK_SIZE = 500
SAMPLE_SIZE = 20


async def active_rules(db: AsyncSession, user: User) -> list[CategorizationRule]:
    """The user's active rules in evaluation order: priority high to low, then oldest first."""
    rows = await db.scalars(
        select(CategorizationRule)
        .where(CategorizationRule.user_id == user.id, CategorizationRule.is_active.is_(True))
        .order_by(CategorizationRule.priority.desc(), CategorizationRule.id.asc())
    )
    return list(rows)


@dataclass
class CategorizeResult:
    considered: int = 0
    matched: int = 0
    updated: int = 0
    sample: list[tuple[int, int, int]] = field(default_factory=list)  # (txn, category, rule)


async def categorize_for_user(
    db: AsyncSession,
    user: User,
    *,
    account_id: int | None,
    date_from: dt.date | None,
    date_to: dt.date | None,
    include_rule_assigned: bool,
    dry_run: bool,
) -> CategorizeResult:
    """Run the user's rules over uncategorized (and optionally rule-assigned) transactions.

    Manually categorized transactions are never touched. Rows that no longer match any rule are
    left as they are. Nothing is written when `dry_run` is true.
    """
    rules = await active_rules(db, user)
    result = CategorizeResult()
    if not rules:
        return result

    eligible = (
        or_(Transaction.category_id.is_(None), Transaction.category_source == CategorySource.RULE)
        if include_rule_assigned
        else Transaction.category_id.is_(None)
    )
    base = (
        select(Transaction.id, Transaction.description, Transaction.amount, Transaction.category_id)
        .join(Account, Account.id == Transaction.account_id)
        .where(Account.user_id == user.id, eligible)
    )
    if account_id is not None:
        base = base.where(Transaction.account_id == account_id)
    if date_from is not None:
        base = base.where(Transaction.date >= date_from)
    if date_to is not None:
        base = base.where(Transaction.date <= date_to)

    changes: dict[int, list[int]] = {}  # category_id -> transaction ids
    last_id = 0
    while True:
        chunk = (
            await db.execute(
                base.where(Transaction.id > last_id).order_by(Transaction.id).limit(CHUNK_SIZE)
            )
        ).all()
        if not chunk:
            break
        last_id = chunk[-1].id
        for txn_id, description, amount, current_category in chunk:
            result.considered += 1
            rule = first_match(rules, description, amount)
            if rule is None:
                continue
            result.matched += 1
            if rule.category_id == current_category:
                continue
            result.updated += 1
            changes.setdefault(rule.category_id, []).append(txn_id)
            if len(result.sample) < SAMPLE_SIZE:
                result.sample.append((txn_id, rule.category_id, rule.id))

    if not dry_run:
        for category_id, ids in changes.items():
            for start in range(0, len(ids), CHUNK_SIZE):
                await db.execute(
                    update(Transaction)
                    .where(Transaction.id.in_(ids[start : start + CHUNK_SIZE]))
                    .values(category_id=category_id, category_source=CategorySource.RULE)
                )
        await db.commit()
    return result
