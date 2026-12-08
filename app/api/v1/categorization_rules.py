"""Categorization rule endpoints (scoped to the authenticated user)."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.exceptions import NotFoundError, ValidationError
from app.core.rules import validate_pattern
from app.database import get_db
from app.models import CategorizationRule, PatternType, User
from app.schemas.categorization_rule import RuleCreate, RuleRead, RuleUpdate
from app.services.category_access import get_visible_category

router = APIRouter()

# Each rule is evaluated for every transaction that is categorized, and regexes are the costly
# kind, so both are capped per user.
MAX_RULES_PER_USER = 100
MAX_REGEX_RULES_PER_USER = 20


async def _check_limits(
    db: AsyncSession, user: User, adding_regex: bool, adding_rule: bool
) -> None:
    """Enforce the per-user caps. Call this in the same transaction as the write.

    The user's row is locked first so concurrent requests for the same user queue up behind each
    other (the lock is held until commit); otherwise two requests could both pass the count and
    exceed the cap. SQLite ignores FOR UPDATE, which is fine because tests are single-writer.
    """
    await db.execute(select(User.id).where(User.id == user.id).with_for_update())
    if adding_rule:
        total = await db.scalar(
            select(func.count())
            .select_from(CategorizationRule)
            .where(CategorizationRule.user_id == user.id)
        )
        if (total or 0) >= MAX_RULES_PER_USER:
            raise HTTPException(409, f"At most {MAX_RULES_PER_USER} rules are allowed per user")
    if adding_regex:
        regexes = await db.scalar(
            select(func.count())
            .select_from(CategorizationRule)
            .where(
                CategorizationRule.user_id == user.id,
                CategorizationRule.pattern_type == PatternType.REGEX,
            )
        )
        if (regexes or 0) >= MAX_REGEX_RULES_PER_USER:
            raise HTTPException(
                409, f"At most {MAX_REGEX_RULES_PER_USER} regex rules are allowed per user"
            )


async def _get_owned(db: AsyncSession, rule_id: int, user: User) -> CategorizationRule:
    rule = await db.scalar(
        select(CategorizationRule).where(
            CategorizationRule.id == rule_id, CategorizationRule.user_id == user.id
        )
    )
    if rule is None:
        raise NotFoundError("Rule", str(rule_id))
    return rule


@router.post("", response_model=RuleRead, status_code=status.HTTP_201_CREATED)
async def create_rule(
    payload: RuleCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CategorizationRule:
    await get_visible_category(db, payload.category_id, user)
    await _check_limits(
        db, user, adding_regex=payload.pattern_type is PatternType.REGEX, adding_rule=True
    )
    rule = CategorizationRule(user_id=user.id, **payload.model_dump())
    db.add(rule)
    await db.commit()
    await db.refresh(rule)
    return rule


@router.get("", response_model=list[RuleRead])
async def list_rules(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> list[CategorizationRule]:
    """Rules in evaluation order: highest priority first, then oldest first."""
    rows = await db.scalars(
        select(CategorizationRule)
        .where(CategorizationRule.user_id == user.id)
        .order_by(CategorizationRule.priority.desc(), CategorizationRule.id.asc())
    )
    return list(rows)


@router.get("/{rule_id}", response_model=RuleRead)
async def get_rule(
    rule_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CategorizationRule:
    return await _get_owned(db, rule_id, user)


@router.patch("/{rule_id}", response_model=RuleRead)
async def update_rule(
    rule_id: int,
    payload: RuleUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CategorizationRule:
    rule = await _get_owned(db, rule_id, user)
    changes = payload.model_dump(exclude_unset=True)
    if "category_id" in changes:
        await get_visible_category(db, changes["category_id"], user)
    try:
        validate_pattern(
            changes.get("pattern_type", rule.pattern_type),
            changes.get("pattern_value", rule.pattern_value),
        )
    except ValueError as exc:
        raise ValidationError(str(exc)) from None
    becomes_regex = changes.get("pattern_type") is PatternType.REGEX
    await _check_limits(
        db,
        user,
        adding_regex=becomes_regex and rule.pattern_type is not PatternType.REGEX,
        adding_rule=False,
    )
    for field, value in changes.items():
        setattr(rule, field, value)
    await db.commit()
    await db.refresh(rule)
    return rule


@router.delete("/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rule(
    rule_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    rule = await _get_owned(db, rule_id, user)
    await db.delete(rule)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
