"""Transaction endpoint tests."""

from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category
from tests.conftest import register_and_login

URL = "/api/v1/transactions"
Headers = dict[str, str]


async def _account(client: AsyncClient, headers: Headers, name: str = "Main") -> int:
    r = await client.post(
        "/api/v1/accounts", json={"name": name, "type": "checking"}, headers=headers
    )
    return int(r.json()["id"])


async def _txn(
    client: AsyncClient, headers: Headers, account_id: int, **over: Any
) -> dict[str, Any]:
    body = {
        "account_id": account_id,
        "amount": "-10.00",
        "description": "Coffee",
        "date": "2026-03-01",
        **over,
    }
    r = await client.post(URL, json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def _balance(client: AsyncClient, headers: Headers, account_id: int) -> Decimal:
    r = await client.get(f"/api/v1/accounts/{account_id}", headers=headers)
    return Decimal(r.json()["balance"])


@pytest.fixture
async def account_id(client: AsyncClient, auth_headers: Headers) -> int:
    return await _account(client, auth_headers)


@pytest.fixture
async def global_category(db_session: AsyncSession) -> int:
    cat = Category(name="Food")
    db_session.add(cat)
    await db_session.commit()
    return cat.id


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(URL)).status_code == 401
    assert (await client.post(URL, json={})).status_code == 401
    assert (await client.get(f"{URL}/1")).status_code == 401
    assert (await client.patch(f"{URL}/1", json={})).status_code == 401
    assert (await client.delete(f"{URL}/1")).status_code == 401


async def test_create_derives_is_income_and_ignores_client_value(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    expense = await _txn(client, auth_headers, account_id, amount="-4.50", is_income=True)
    income = await _txn(client, auth_headers, account_id, amount="2000.00")
    assert expense["is_income"] is False
    assert income["is_income"] is True
    assert Decimal(expense["amount"]) == Decimal("-4.50")


@pytest.mark.parametrize(
    "bad",
    [
        {"amount": "0"},
        {"amount": "1.234"},
        {"amount": "10000000000.00"},
        {"description": "   "},
        {"date": "not-a-date"},
        {"metadata": {"blob": "x" * 5000}},
    ],
)
async def test_create_rejects_invalid_input(
    client: AsyncClient, auth_headers: Headers, account_id: int, bad: dict[str, Any]
) -> None:
    body = {"account_id": account_id, "amount": "-1.00", "description": "x", "date": "2026-01-01"}
    r = await client.post(URL, json={**body, **bad}, headers=auth_headers)
    assert r.status_code == 422


async def test_create_checks_account_and_category_access(
    client: AsyncClient, auth_headers: Headers, account_id: int, global_category: int
) -> None:
    other = await register_and_login(client, "other@example.com")
    other_account = await _account(client, other, "Theirs")
    other_cat = (
        await client.post("/api/v1/categories", json={"name": "Private"}, headers=other)
    ).json()["id"]
    body = {"amount": "-1.00", "description": "x", "date": "2026-01-01"}

    r = await client.post(URL, json={**body, "account_id": other_account}, headers=auth_headers)
    assert r.status_code == 404
    r = await client.post(
        URL, json={**body, "account_id": account_id, "category_id": other_cat}, headers=auth_headers
    )
    assert r.status_code == 404
    r = await client.post(
        URL,
        json={**body, "account_id": account_id, "category_id": global_category},
        headers=auth_headers,
    )
    assert r.status_code == 201


async def test_metadata_round_trip(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    created = await _txn(client, auth_headers, account_id, metadata={"source": "manual", "n": 1})
    assert created["metadata"] == {"source": "manual", "n": 1}
    fetched = (await client.get(f"{URL}/{created['id']}", headers=auth_headers)).json()
    assert fetched["metadata"] == {"source": "manual", "n": 1}


async def test_other_users_transaction_is_404(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    txn = await _txn(client, auth_headers, account_id)
    other = await register_and_login(client, "other@example.com")
    url = f"{URL}/{txn['id']}"
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.patch(url, json={"description": "x"}, headers=other)).status_code == 404
    assert (await client.delete(url, headers=other)).status_code == 404
    assert (await client.get(url, headers=auth_headers)).status_code == 200


async def test_patch_updates_fields_and_flips_is_income(
    client: AsyncClient, auth_headers: Headers, account_id: int, global_category: int
) -> None:
    txn = await _txn(client, auth_headers, account_id, category_id=global_category)
    url = f"{URL}/{txn['id']}"

    r = await client.patch(
        url, json={"amount": "25.00", "description": "Refund"}, headers=auth_headers
    )
    assert r.status_code == 200
    assert r.json()["is_income"] is True
    assert r.json()["category_id"] == global_category  # untouched

    r = await client.patch(url, json={"category_id": None, "metadata": None}, headers=auth_headers)
    assert r.json()["category_id"] is None


async def test_patch_rejects_null_for_required_fields(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    txn = await _txn(client, auth_headers, account_id)
    for field in ("amount", "description", "date", "account_id"):
        r = await client.patch(f"{URL}/{txn['id']}", json={field: None}, headers=auth_headers)
        assert r.status_code == 422


async def test_patch_moves_between_own_accounts_only(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    second = await _account(client, auth_headers, "Savings")
    other = await register_and_login(client, "other@example.com")
    theirs = await _account(client, other, "Theirs")
    txn = await _txn(client, auth_headers, account_id)
    url = f"{URL}/{txn['id']}"

    assert (
        await client.patch(url, json={"account_id": theirs}, headers=auth_headers)
    ).status_code == 404
    r = await client.patch(url, json={"account_id": second}, headers=auth_headers)
    assert r.json()["account_id"] == second


async def test_account_balance_tracks_create_patch_delete(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    a = await _txn(client, auth_headers, account_id, amount="100.00")
    b = await _txn(client, auth_headers, account_id, amount="-30.00")
    assert await _balance(client, auth_headers, account_id) == Decimal("70.00")

    await client.patch(f"{URL}/{b['id']}", json={"amount": "-50.00"}, headers=auth_headers)
    assert await _balance(client, auth_headers, account_id) == Decimal("50.00")

    await client.delete(f"{URL}/{a['id']}", headers=auth_headers)
    assert await _balance(client, auth_headers, account_id) == Decimal("-50.00")
    assert (await client.get(f"{URL}/{a['id']}", headers=auth_headers)).status_code == 404


async def test_deleting_account_removes_its_transactions(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    await _txn(client, auth_headers, account_id)
    await client.delete(f"/api/v1/accounts/{account_id}", headers=auth_headers)
    assert (await client.get(URL, headers=auth_headers)).json()["total"] == 0


# --- listing -------------------------------------------------------------------------------


@pytest.fixture
async def seeded(
    client: AsyncClient, auth_headers: Headers, account_id: int, global_category: int
) -> dict[str, int]:
    """Five transactions across two accounts, plus another user's noise."""
    savings = await _account(client, auth_headers, "Savings")
    await _txn(
        client,
        auth_headers,
        account_id,
        amount="-5.00",
        description="Coffee Shop",
        date="2026-01-10",
        category_id=global_category,
    )
    await _txn(
        client,
        auth_headers,
        account_id,
        amount="-50.00",
        description="Groceries 100% fresh",
        date="2026-02-10",
        category_id=global_category,
    )
    await _txn(
        client,
        auth_headers,
        account_id,
        amount="-20.00",
        description="Taxi_ride",
        date="2026-02-20",
    )
    await _txn(
        client, auth_headers, account_id, amount="3000.00", description="Salary", date="2026-03-01"
    )
    await _txn(
        client, auth_headers, savings, amount="100.00", description="Interest", date="2026-03-05"
    )
    other = await register_and_login(client, "other@example.com")
    await _txn(client, other, await _account(client, other), description="Coffee noise")
    return {"main": account_id, "savings": savings, "food": global_category}


async def _list(client: AsyncClient, headers: Headers, **params: Any) -> dict[str, Any]:
    r = await client.get(URL, params=params, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


def _descriptions(page: dict[str, Any]) -> list[str]:
    return [t["description"] for t in page["items"]]


async def test_list_only_returns_own_transactions(
    client: AsyncClient, auth_headers: Headers, seeded: dict[str, int]
) -> None:
    page = await _list(client, auth_headers)
    assert page["total"] == 5
    assert "Coffee noise" not in _descriptions(page)


async def test_filters(client: AsyncClient, auth_headers: Headers, seeded: dict[str, int]) -> None:
    async def names(**params: Any) -> set[str]:
        return set(_descriptions(await _list(client, auth_headers, **params)))

    assert await names(account_id=seeded["savings"]) == {"Interest"}
    assert await names(category_id=seeded["food"]) == {"Coffee Shop", "Groceries 100% fresh"}
    assert await names(uncategorized="true") == {"Taxi_ride", "Salary", "Interest"}
    assert await names(is_income="true") == {"Salary", "Interest"}
    assert await names(min_amount="-20", max_amount="-5") == {"Coffee Shop", "Taxi_ride"}
    # inclusive date bounds
    assert await names(date_from="2026-02-10", date_to="2026-02-20") == {
        "Groceries 100% fresh",
        "Taxi_ride",
    }
    # combined
    assert await names(account_id=seeded["main"], is_income="false", date_from="2026-02-01") == {
        "Groceries 100% fresh",
        "Taxi_ride",
    }


async def test_search_is_case_insensitive_and_treats_wildcards_literally(
    client: AsyncClient, auth_headers: Headers, seeded: dict[str, int]
) -> None:
    assert _descriptions(await _list(client, auth_headers, q="COFFEE")) == ["Coffee Shop"]
    assert _descriptions(await _list(client, auth_headers, q="100%")) == ["Groceries 100% fresh"]
    assert _descriptions(await _list(client, auth_headers, q="taxi_")) == ["Taxi_ride"]
    assert (await _list(client, auth_headers, q="%"))["total"] == 1  # only the literal percent sign
    assert (await _list(client, auth_headers, q="_"))["total"] == 1


@pytest.mark.parametrize(
    "params",
    [
        {"date_from": "2026-03-01", "date_to": "2026-01-01"},
        {"min_amount": "10", "max_amount": "1"},
        {"uncategorized": "true", "category_id": "1"},
        {"limit": "201"},
        {"limit": "0"},
        {"offset": "-1"},
        {"sort_by": "description"},
        {"order": "sideways"},
        {"unknown": "x"},
    ],
)
async def test_invalid_list_params_rejected(
    client: AsyncClient, auth_headers: Headers, params: dict[str, str]
) -> None:
    assert (await client.get(URL, params=params, headers=auth_headers)).status_code == 422


async def test_pagination_is_complete_disjoint_and_total_ignores_paging(
    client: AsyncClient, auth_headers: Headers, seeded: dict[str, int]
) -> None:
    seen: list[int] = []
    for offset in (0, 2, 4):
        page = await _list(client, auth_headers, limit=2, offset=offset)
        assert page["total"] == 5
        assert (page["limit"], page["offset"]) == (2, offset)
        seen += [t["id"] for t in page["items"]]
    assert len(seen) == len(set(seen)) == 5

    beyond = await _list(client, auth_headers, limit=2, offset=50)
    assert beyond["items"] == []
    assert beyond["total"] == 5


async def test_sorting_by_each_column_and_direction(
    client: AsyncClient, auth_headers: Headers, seeded: dict[str, int]
) -> None:
    by_date = await _list(client, auth_headers, sort_by="date", order="asc")
    assert [t["date"] for t in by_date["items"]] == sorted(t["date"] for t in by_date["items"])

    by_amount = await _list(client, auth_headers, sort_by="amount", order="desc")
    amounts = [Decimal(t["amount"]) for t in by_amount["items"]]
    assert amounts == sorted(amounts, reverse=True)

    default = await _list(client, auth_headers)
    assert default["items"][0]["description"] == "Interest"  # newest date first

    by_created = await _list(client, auth_headers, sort_by="created_at", order="asc")
    ids = [t["id"] for t in by_created["items"]]
    assert ids == sorted(ids)


async def test_ties_are_broken_by_id_so_pages_are_stable(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    for i in range(6):
        await _txn(client, auth_headers, account_id, description=f"same {i}", date="2026-01-01")
    first = await _list(client, auth_headers, limit=3, offset=0, order="asc")
    second = await _list(client, auth_headers, limit=3, offset=3, order="asc")
    ids = [t["id"] for t in first["items"] + second["items"]]
    assert ids == sorted(ids)
    assert len(set(ids)) == 6
