"""Spending insight endpoint tests."""

import calendar
import datetime as dt
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category
from tests.conftest import register_and_login

SPENDING = "/api/v1/insights/spending-by-category"
MONTHLY = "/api/v1/insights/monthly"
Headers = dict[str, str]
TODAY = dt.datetime.now(dt.UTC).date()


def day(offset: int = 0) -> str:
    return (TODAY - dt.timedelta(days=offset)).isoformat()


@pytest.fixture
async def cats(db_session: AsyncSession) -> dict[str, int]:
    shopping = Category(name="Shopping")
    food = Category(name="Food")
    transfers = Category(name="Savings & Transfers")
    db_session.add_all([shopping, food, transfers])
    await db_session.commit()
    gadgets = Category(name="Gadgets", parent_id=shopping.id)
    db_session.add(gadgets)
    await db_session.commit()
    return {
        "shopping": shopping.id,
        "food": food.id,
        "transfers": transfers.id,
        "gadgets": gadgets.id,
    }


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


async def seed(client: AsyncClient, h: Headers, acc: int, cats: dict[str, int]) -> None:
    # current 30-day window (default window is 90 days; previous window is the 90 days before)
    await add(client, h, acc, "2000.00", day(1))  # income, ignored
    await add(client, h, acc, "-300.00", day(2), cats["food"])
    await add(client, h, acc, "-100.00", day(3), cats["shopping"])
    await add(client, h, acc, "-60.00", day(4), cats["gadgets"])
    await add(client, h, acc, "-40.00", day(5))  # uncategorized
    await add(client, h, acc, "-900.00", day(6), cats["transfers"])  # excluded
    await add(client, h, acc, "+25.00", day(7), cats["food"])  # refund: not netted
    # previous 90-day window
    await add(client, h, acc, "-200.00", day(100), cats["food"])
    await add(client, h, acc, "-100.00", day(110), cats["shopping"])


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(SPENDING)).status_code == 401
    assert (await client.get(MONTHLY)).status_code == 401


async def test_spending_rolls_up_to_parent_with_previous_period(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await seed(client, auth_headers, account_id, cats)
    body = (await client.get(SPENDING, headers=auth_headers)).json()
    assert (body["total"], body["previous_total"]) == ("500.00", "300.00")
    assert body["change_pct"] == "0.6667"
    rows = {r["name"]: r for r in body["categories"]}
    assert [r["name"] for r in body["categories"]] == ["Food", "Shopping", "Uncategorized"]
    assert (rows["Food"]["total"], rows["Food"]["share"], rows["Food"]["transaction_count"]) == (
        "300.00",
        "0.6000",
        1,
    )
    assert rows["Shopping"]["total"] == "160.00"  # Gadgets rolled up into Shopping
    assert rows["Shopping"]["transaction_count"] == 2
    assert (rows["Food"]["previous_total"], rows["Food"]["change_pct"]) == ("200.00", "0.5000")
    assert rows["Uncategorized"]["category_id"] is None
    assert rows["Uncategorized"]["change_pct"] is None  # nothing before
    assert body["previous_period"]["date_to"] == (TODAY - dt.timedelta(days=90)).isoformat()


async def test_group_by_category_keeps_subcategories_apart(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await seed(client, auth_headers, account_id, cats)
    body = (await client.get(f"{SPENDING}?group_by=category", headers=auth_headers)).json()
    totals = {r["name"]: r["total"] for r in body["categories"]}
    assert totals["Gadgets"] == "60.00"
    assert totals["Shopping"] == "100.00"


async def test_spending_filters_and_validation(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    other = (
        await client.post(
            "/api/v1/accounts", json={"name": "B", "type": "savings"}, headers=auth_headers
        )
    ).json()["id"]
    await seed(client, auth_headers, account_id, cats)
    await add(client, auth_headers, other, "-77.00", day(1), cats["food"])
    only_b = (await client.get(f"{SPENDING}?account_id={other}", headers=auth_headers)).json()
    assert only_b["total"] == "77.00"
    narrow = (
        await client.get(f"{SPENDING}?date_from={day(2)}&date_to={day(2)}", headers=auth_headers)
    ).json()
    assert narrow["total"] == "300.00"
    assert narrow["previous_period"]["date_from"] == narrow["previous_period"]["date_to"]
    assert (await client.get(f"{SPENDING}?group_by=nope", headers=auth_headers)).status_code == 422
    bad = f"{SPENDING}?date_from={day(0)}&date_to={day(5)}"
    assert (await client.get(bad, headers=auth_headers)).status_code == 422


async def test_isolation_and_empty_results(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await seed(client, auth_headers, account_id, cats)
    other = await register_and_login(client, "other@example.com")
    empty = (await client.get(SPENDING, headers=other)).json()
    assert (empty["total"], empty["change_pct"], empty["categories"]) == ("0.00", None, [])
    assert (
        await client.get(f"{SPENDING}?account_id={account_id}", headers=other)
    ).status_code == 404
    assert (
        await client.get(f"{MONTHLY}?account_id={account_id}", headers=other)
    ).status_code == 404


def month_start(offset: int) -> dt.date:
    index = TODAY.year * 12 + TODAY.month - 1 + offset
    return dt.date(index // 12, index % 12 + 1, 1)


async def test_monthly_is_zero_filled_ordered_and_excludes_transfers(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    this_month, two_back = month_start(0), month_start(-2)
    last_day_two_back = dt.date(
        two_back.year, two_back.month, calendar.monthrange(two_back.year, two_back.month)[1]
    )
    await add(client, auth_headers, account_id, "1000.00", this_month.isoformat())
    await add(client, auth_headers, account_id, "-250.00", this_month.isoformat(), cats["food"])
    await add(
        client, auth_headers, account_id, "-500.00", this_month.isoformat(), cats["transfers"]
    )
    await add(client, auth_headers, account_id, "-80.00", last_day_two_back.isoformat())
    await add(client, auth_headers, account_id, "-10.00", month_start(-3).isoformat())  # outside

    body = (await client.get(f"{MONTHLY}?months=3", headers=auth_headers)).json()
    months = body["months"]
    assert [m["month"] for m in months] == [
        f"{d.year:04d}-{d.month:02d}" for d in (month_start(-2), month_start(-1), this_month)
    ]
    assert months[0] == {
        "month": months[0]["month"],
        "income": "0.00",
        "expenses": "80.00",
        "net": "-80.00",
        "savings_rate": None,
    }
    assert months[1]["expenses"] == "0.00"  # zero-filled gap
    assert (months[2]["income"], months[2]["expenses"], months[2]["net"]) == (
        "1000.00",
        "250.00",
        "750.00",
    )
    assert months[2]["savings_rate"] == "0.7500"


@pytest.mark.parametrize("months", [0, 25])
async def test_monthly_bounds(client: AsyncClient, auth_headers: Headers, months: int) -> None:
    assert (await client.get(f"{MONTHLY}?months={months}", headers=auth_headers)).status_code == 422


async def test_monthly_default_is_twelve_months_for_a_new_user(
    client: AsyncClient, auth_headers: Headers
) -> None:
    months = (await client.get(MONTHLY, headers=auth_headers)).json()["months"]
    assert len(months) == 12
    assert all(m["income"] == "0.00" and m["savings_rate"] is None for m in months)


@pytest.mark.parametrize("url", [SPENDING, "/api/v1/health-score"])
async def test_dates_before_1900_are_rejected_not_a_server_error(
    client: AsyncClient, auth_headers: Headers, url: str
) -> None:
    for query in ("date_from=0001-01-01&date_to=0001-02-01", "date_from=1899-12-31"):
        r = await client.get(f"{url}?{query}", headers=auth_headers)
        assert r.status_code == 422, r.text
    ok = await client.get(f"{url}?date_from=1900-01-01&date_to=1900-01-31", headers=auth_headers)
    assert ok.status_code == 200
