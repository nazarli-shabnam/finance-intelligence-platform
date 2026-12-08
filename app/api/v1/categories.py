"""Category endpoints: global defaults (read-only) plus the user's own categories."""

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.core.exceptions import ForbiddenError, NotFoundError
from app.database import get_db
from app.models import Category, User
from app.schemas.category import CategoryCreate, CategoryRead, CategoryTree, CategoryUpdate

router = APIRouter()


def _read(category: Category) -> CategoryRead:
    return CategoryRead(
        id=category.id,
        name=category.name,
        parent_id=category.parent_id,
        color=category.color,
        icon=category.icon,
        is_global=category.user_id is None,
        created_at=category.created_at,
    )


async def _visible(db: AsyncSession, user: User) -> dict[int, Category]:
    """Global categories plus the user's own, keyed by id."""
    rows = await db.scalars(
        select(Category).where(or_(Category.user_id.is_(None), Category.user_id == user.id))
    )
    return {c.id: c for c in rows}


async def _get_visible(db: AsyncSession, category_id: int, user: User) -> Category:
    category = (await _visible(db, user)).get(category_id)
    if category is None:
        raise NotFoundError("Category", str(category_id))
    return category


async def _get_owned(db: AsyncSession, category_id: int, user: User) -> Category:
    category = await _get_visible(db, category_id, user)
    if category.user_id is None:
        raise ForbiddenError("Default categories cannot be modified")
    return category


async def _check_parent(
    db: AsyncSession, parent_id: int | None, user: User, self_id: int | None = None
) -> None:
    """The parent must be visible to the user and must not create a cycle."""
    if parent_id is None:
        return
    visible = await _visible(db, user)
    if parent_id not in visible:
        raise NotFoundError("Category", str(parent_id))
    node: Category | None = visible[parent_id]
    while node is not None and self_id is not None:
        if node.id == self_id:
            raise HTTPException(
                422,
                "A category cannot be moved under itself or its own descendants",
            )
        node = visible.get(node.parent_id) if node.parent_id is not None else None


async def _assert_unique_sibling(
    db: AsyncSession, name: str, parent_id: int | None, user: User, self_id: int | None = None
) -> None:
    stmt = select(Category.id).where(
        or_(Category.user_id.is_(None), Category.user_id == user.id),
        func.lower(Category.name) == name.lower(),
        Category.parent_id.is_(None) if parent_id is None else Category.parent_id == parent_id,
    )
    if self_id is not None:
        stmt = stmt.where(Category.id != self_id)
    if await db.scalar(stmt.limit(1)) is not None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A category with this name already exists here"
        )


@router.get("", response_model=list[CategoryTree])
async def list_categories(
    db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user)
) -> list[CategoryTree]:
    visible = await _visible(db, user)
    nodes = {cid: CategoryTree(**_read(c).model_dump()) for cid, c in visible.items()}
    roots: list[CategoryTree] = []
    for node in nodes.values():
        parent = nodes.get(node.parent_id) if node.parent_id is not None else None
        (parent.children if parent else roots).append(node)

    def sort(items: list[CategoryTree]) -> None:
        items.sort(key=lambda n: n.name.lower())
        for item in items:
            sort(item.children)

    sort(roots)
    return roots


@router.post("", response_model=CategoryRead, status_code=status.HTTP_201_CREATED)
async def create_category(
    payload: CategoryCreate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CategoryRead:
    await _check_parent(db, payload.parent_id, user)
    await _assert_unique_sibling(db, payload.name, payload.parent_id, user)
    category = Category(user_id=user.id, **payload.model_dump())
    db.add(category)
    await db.commit()
    await db.refresh(category)
    return _read(category)


@router.get("/{category_id}", response_model=CategoryRead)
async def get_category(
    category_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CategoryRead:
    return _read(await _get_visible(db, category_id, user))


@router.patch("/{category_id}", response_model=CategoryRead)
async def update_category(
    category_id: int,
    payload: CategoryUpdate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> CategoryRead:
    category = await _get_owned(db, category_id, user)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("name") is None:
        changes.pop("name", None)
    new_parent = changes.get("parent_id", category.parent_id)
    new_name = changes.get("name", category.name)
    if "parent_id" in changes:
        await _check_parent(db, new_parent, user, self_id=category.id)
    if "parent_id" in changes or "name" in changes:
        await _assert_unique_sibling(db, new_name, new_parent, user, self_id=category.id)
    for field, value in changes.items():
        setattr(category, field, value)
    await db.commit()
    await db.refresh(category)
    return _read(category)


@router.delete("/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_category(
    category_id: int,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Response:
    """Delete a category. Transactions that used it become uncategorized."""
    category = await _get_owned(db, category_id, user)
    has_children = await db.scalar(
        select(Category.id).where(Category.parent_id == category.id).limit(1)
    )
    if has_children is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Delete or move the subcategories first")
    await db.delete(category)
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
