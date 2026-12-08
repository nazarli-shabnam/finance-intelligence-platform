"""Which categories a user may see: global defaults plus their own."""

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import NotFoundError
from app.models import Category, User


async def visible_categories(db: AsyncSession, user: User) -> dict[int, Category]:
    """Global categories plus the user's own, keyed by id."""
    rows = await db.scalars(
        select(Category).where(or_(Category.user_id.is_(None), Category.user_id == user.id))
    )
    return {c.id: c for c in rows}


async def get_visible_category(db: AsyncSession, category_id: int, user: User) -> Category:
    category = (await visible_categories(db, user)).get(category_id)
    if category is None:
        raise NotFoundError("Category", str(category_id))
    return category
