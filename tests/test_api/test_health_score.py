"""Health score endpoint tests."""

import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category
from tests.conftest import register_and_login

URL = "/api/v1/health-score"
Headers = dict[str, str]
TODAY = dt.datetime.now(dt.UTC).date()


def day(offset: int = 0) -> str:
    return (TODAY - dt.timedelta(days=offset)).isoformat()


@pytest.fixture
async def cats(db_session: AsyncSession) -> dict[str, int]:
    shopping = Category(name="Shopping")
    transfers = Category(name="Savings & Transfers")
    food = Category(name="Food")
    db_session.add_all([shopping, transfers, food])
    await db_session.commit()
    sub = Category(name="Gadgets", parent_id=shopping.id, user_id=None)
    db_session.add(sub)
    await db_session.commit()
    return {"shopping": shopping.id, "transfers": transfers.id, "food": food.id, "sub": sub.id}


@pytest.fixture
async def account_id(client: AsyncClient, auth_headers: Headers) -> int:
    r = await client.post(
        "/api/v1/accounts", json={"name": "A", "type": "checking"}, headers=auth_headers
    )
    return int(r.json()["id"])


async def add(
    client: AsyncClient,
    headers: Headers,
    account_id: int,
    amount: str,
    when: str,
    category: int | None = None,
) -> None:
    body: dict[str, Any] = {
        "account_id": account_id,
        "amount": amount,
        "description": "t",
        "date": when,
    }
    if category is not None:
        body["category_id"] = category
    assert (
        await client.post("/api/v1/transactions", json=body, headers=headers)
    ).status_code == 201


async def seed(
    client: AsyncClient, headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await add(client, headers, account_id, "1000.00", day(1))  # income
    await add(client, headers, account_id, "-300.00", day(2), cats["food"])
    await add(client, headers, account_id, "-100.00", day(3), cats["shopping"])
    await add(client, headers, account_id, "-100.00", day(4), cats["sub"])  # child of Shopping
    await add(client, headers, account_id, "-50.00", day(5))  # uncategorized
    await add(client, headers, account_id, "-500.00", day(6), cats["transfers"])  # excluded


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(URL)).status_code == 401


async def test_known_data_gives_the_expected_breakdown(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await seed(client, auth_headers, account_id, cats)
    body = (await client.get(URL, headers=auth_headers)).json()
    # income 1000, expenses 550 (transfers excluded): saved 45%, discretionary 200/550 = 36.36%
    assert (body["income"], body["expenses"], body["transfers"]) == ("1000.00", "550.00", "500.00")
    by_name = {c["name"]: c for c in body["components"]}
    assert by_name["savings_rate"]["value"] == "0.4500"
    assert by_name["savings_rate"]["points"] == "70.0"
    assert by_name["discretionary_share"]["value"] == "0.3636"
    assert by_name["discretionary_share"]["points"] == "23.6"
    assert (body["score"], body["label"]) == (94, "excellent")
    assert body["data_quality"] == {"transaction_count": 6, "uncategorized_expense_share": "0.0909"}


async def test_window_and_account_filters(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    other = (
        await client.post(
            "/api/v1/accounts", json={"name": "B", "type": "savings"}, headers=auth_headers
        )
    ).json()["id"]
    await seed(client, auth_headers, account_id, cats)
    await add(client, auth_headers, other, "-999.00", day(1))
    only_a = (await client.get(f"{URL}?account_id={account_id}", headers=auth_headers)).json()
    assert only_a["expenses"] == "550.00"
    narrow = (
        await client.get(f"{URL}?date_from={day(3)}&date_to={day(3)}", headers=auth_headers)
    ).json()
    assert narrow["score"] is None  # one transaction, no income
    assert narrow["period"] == {"date_from": day(3), "date_to": day(3)}


async def test_empty_user_is_insufficient_data(client: AsyncClient, auth_headers: Headers) -> None:
    body = (await client.get(URL, headers=auth_headers)).json()
    assert (body["score"], body["label"], body["income"]) == (None, "insufficient_data", "0.00")


async def test_other_users_data_is_never_included(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await seed(client, auth_headers, account_id, cats)
    other = await register_and_login(client, "other@example.com")
    body = (await client.get(URL, headers=other)).json()
    assert (body["score"], body["data_quality"]["transaction_count"]) == (None, 0)
    assert (await client.get(f"{URL}?account_id={account_id}", headers=other)).status_code == 404


async def test_invalid_windows(client: AsyncClient, auth_headers: Headers) -> None:
    assert (
        await client.get(f"{URL}?date_from={day(0)}&date_to={day(5)}", headers=auth_headers)
    ).status_code == 422
    assert (
        await client.get(f"{URL}?date_from={day(400)}&date_to={day(0)}", headers=auth_headers)
    ).status_code == 422
    assert (await client.get(f"{URL}?date_from=nope", headers=auth_headers)).status_code == 422
