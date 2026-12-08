"""Category endpoint tests."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Account, AccountType, Category, Transaction, User
from tests.conftest import register_and_login

URL = "/api/v1/categories"


@pytest.fixture
async def globals_(db_session: AsyncSession) -> dict[str, int]:
    """A small global tree: Food -> Groceries, plus Income."""
    food = Category(name="Food", color="#EF6C00")
    income = Category(name="Income")
    db_session.add_all([food, income])
    await db_session.flush()
    groceries = Category(name="Groceries", parent_id=food.id)
    db_session.add(groceries)
    await db_session.commit()
    return {"food": food.id, "income": income.id, "groceries": groceries.id}


async def _create(client: AsyncClient, headers: dict[str, str], **body: Any) -> dict[str, Any]:
    r = await client.post(URL, json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(URL)).status_code == 401


async def test_list_returns_sorted_tree_with_globals_and_own_only(
    client: AsyncClient, auth_headers: dict[str, str], globals_: dict[str, int]
) -> None:
    await _create(client, auth_headers, name="Coffee", parent_id=globals_["food"])
    other = await register_and_login(client, "other@example.com")
    await _create(client, other, name="Secret")

    tree = (await client.get(URL, headers=auth_headers)).json()
    assert [n["name"] for n in tree] == ["Food", "Income"]
    food = tree[0]
    assert food["is_global"] is True
    assert [c["name"] for c in food["children"]] == ["Coffee", "Groceries"]
    assert food["children"][0]["is_global"] is False


async def test_create_validates_parent(
    client: AsyncClient, auth_headers: dict[str, str], globals_: dict[str, int]
) -> None:
    other = await register_and_login(client, "other@example.com")
    theirs = await _create(client, other, name="Theirs")

    r = await client.post(URL, json={"name": "X", "parent_id": theirs["id"]}, headers=auth_headers)
    assert r.status_code == 404
    r = await client.post(URL, json={"name": "X", "parent_id": 9999}, headers=auth_headers)
    assert r.status_code == 404


@pytest.mark.parametrize("bad", [{"color": "red"}, {"color": "#12345"}, {"name": "  "}])
async def test_create_rejects_invalid_input(
    client: AsyncClient, auth_headers: dict[str, str], bad: dict[str, str]
) -> None:
    r = await client.post(URL, json={"name": "Ok", **bad}, headers=auth_headers)
    assert r.status_code == 422


async def test_duplicate_sibling_name_conflicts_case_insensitively(
    client: AsyncClient, auth_headers: dict[str, str], globals_: dict[str, int]
) -> None:
    r = await client.post(URL, json={"name": "food"}, headers=auth_headers)
    assert r.status_code == 409  # clashes with the global top-level "Food"

    await _create(client, auth_headers, name="Pets")
    assert (await client.post(URL, json={"name": "PETS"}, headers=auth_headers)).status_code == 409
    # Same name under a different parent is fine.
    await _create(client, auth_headers, name="Pets", parent_id=globals_["food"])


async def test_get_global_and_other_users_category(
    client: AsyncClient, auth_headers: dict[str, str], globals_: dict[str, int]
) -> None:
    assert (await client.get(f"{URL}/{globals_['food']}", headers=auth_headers)).status_code == 200
    other = await register_and_login(client, "other@example.com")
    theirs = await _create(client, other, name="Theirs")
    url = f"{URL}/{theirs['id']}"
    assert (await client.get(url, headers=auth_headers)).status_code == 404
    assert (await client.patch(url, json={"name": "x"}, headers=auth_headers)).status_code == 404
    assert (await client.delete(url, headers=auth_headers)).status_code == 404


async def test_global_categories_are_read_only(
    client: AsyncClient, auth_headers: dict[str, str], globals_: dict[str, int]
) -> None:
    url = f"{URL}/{globals_['food']}"
    assert (await client.patch(url, json={"name": "x"}, headers=auth_headers)).status_code == 403
    assert (await client.delete(url, headers=auth_headers)).status_code == 403


async def test_update_rename_recolor_and_move_to_top_level(
    client: AsyncClient, auth_headers: dict[str, str], globals_: dict[str, int]
) -> None:
    cat = await _create(client, auth_headers, name="Coffee", parent_id=globals_["food"])
    url = f"{URL}/{cat['id']}"

    r = await client.patch(url, json={"name": "Cafes", "color": "#112233"}, headers=auth_headers)
    assert (r.json()["name"], r.json()["color"], r.json()["parent_id"]) == (
        "Cafes",
        "#112233",
        globals_["food"],
    )

    r = await client.patch(url, json={"parent_id": None}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["parent_id"] is None
    assert r.json()["name"] == "Cafes"  # omitted fields untouched


async def test_update_rejects_cycles(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    a = await _create(client, auth_headers, name="A")
    b = await _create(client, auth_headers, name="B", parent_id=a["id"])
    c = await _create(client, auth_headers, name="C", parent_id=b["id"])
    url = f"{URL}/{a['id']}"

    for bad_parent in (a["id"], b["id"], c["id"]):  # itself, child, grandchild
        r = await client.patch(url, json={"parent_id": bad_parent}, headers=auth_headers)
        assert r.status_code == 422


async def test_delete_blocked_by_children_then_allowed(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    parent = await _create(client, auth_headers, name="Parent")
    child = await _create(client, auth_headers, name="Child", parent_id=parent["id"])

    assert (await client.delete(f"{URL}/{parent['id']}", headers=auth_headers)).status_code == 409
    assert (await client.delete(f"{URL}/{child['id']}", headers=auth_headers)).status_code == 204
    assert (await client.delete(f"{URL}/{parent['id']}", headers=auth_headers)).status_code == 204


async def test_delete_uncategorizes_transactions(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
) -> None:
    cat = await _create(client, auth_headers, name="Temp")
    user = await db_session.get(User, 1)
    assert user is not None
    account = Account(user_id=user.id, name="A", type=AccountType.CHECKING)
    db_session.add(account)
    await db_session.flush()
    txn = Transaction(
        account_id=account.id,
        amount=Decimal("-3.00"),
        description="x",
        date=date(2026, 1, 1),
        category_id=cat["id"],
    )
    db_session.add(txn)
    await db_session.commit()

    assert (await client.delete(f"{URL}/{cat['id']}", headers=auth_headers)).status_code == 204
    await db_session.refresh(txn)
    assert txn.category_id is None
