"""Account endpoint tests."""

from datetime import date
from decimal import Decimal

from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Transaction
from tests.conftest import register_and_login

BODY = {"name": "Main", "type": "checking", "currency": "eur"}


async def _create(client: AsyncClient, headers: dict[str, str], **over: str) -> dict[str, object]:
    r = await client.post("/api/v1/accounts", json={**BODY, **over}, headers=headers)
    assert r.status_code == 201
    return r.json()  # type: ignore[no-any-return]


async def test_create_normalizes_currency_and_starts_at_zero(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    acc = await _create(client, auth_headers)
    assert acc["currency"] == "EUR"
    assert Decimal(str(acc["balance"])) == 0


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/accounts")).status_code == 401
    assert (await client.post("/api/v1/accounts", json=BODY)).status_code == 401


async def test_invalid_input_rejected(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for bad in ({"type": "crypto"}, {"currency": "EURO"}, {"name": ""}):
        r = await client.post("/api/v1/accounts", json={**BODY, **bad}, headers=auth_headers)
        assert r.status_code == 422


async def test_get_update_delete(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    acc = await _create(client, auth_headers)
    url = f"/api/v1/accounts/{acc['id']}"

    assert (await client.get(url, headers=auth_headers)).json()["name"] == "Main"

    r = await client.patch(url, json={"name": "Renamed", "currency": "gbp"}, headers=auth_headers)
    assert r.status_code == 200
    assert (r.json()["name"], r.json()["currency"]) == ("Renamed", "GBP")

    assert (await client.delete(url, headers=auth_headers)).status_code == 204
    assert (await client.get(url, headers=auth_headers)).status_code == 404


async def test_list_only_returns_own_accounts(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    await _create(client, auth_headers, name="Mine")
    other = await register_and_login(client, "other@example.com")
    await _create(client, other, name="Theirs")

    names = [a["name"] for a in (await client.get("/api/v1/accounts", headers=auth_headers)).json()]
    assert names == ["Mine"]


async def test_other_users_account_is_404(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    acc = await _create(client, auth_headers)
    url = f"/api/v1/accounts/{acc['id']}"
    other = await register_and_login(client, "other@example.com")

    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.patch(url, json={"name": "x"}, headers=other)).status_code == 404
    assert (await client.delete(url, headers=other)).status_code == 404
    assert (await client.get(url, headers=auth_headers)).status_code == 200


async def test_balance_is_sum_of_signed_transactions(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
) -> None:
    acc = await _create(client, auth_headers)
    empty = await _create(client, auth_headers, name="Empty")
    db_session.add_all(
        Transaction(
            account_id=acc["id"], amount=Decimal(amount), description="t", date=date(2026, 1, 1)
        )
        for amount in ("1000.00", "-250.50", "-49.50")
    )
    await db_session.commit()

    one = await client.get(f"/api/v1/accounts/{acc['id']}", headers=auth_headers)
    assert Decimal(one.json()["balance"]) == Decimal("700.00")

    balances = {
        a["id"]: Decimal(a["balance"])
        for a in (await client.get("/api/v1/accounts", headers=auth_headers)).json()
    }
    assert balances == {acc["id"]: Decimal("700.00"), empty["id"]: Decimal("0")}


async def test_delete_removes_account_transactions(
    client: AsyncClient, auth_headers: dict[str, str], db_session: AsyncSession
) -> None:
    acc = await _create(client, auth_headers)
    db_session.add(
        Transaction(
            account_id=acc["id"], amount=Decimal("5.00"), description="t", date=date(2026, 1, 1)
        )
    )
    await db_session.commit()

    assert (
        await client.delete(f"/api/v1/accounts/{acc['id']}", headers=auth_headers)
    ).status_code == 204
    db_session.expire_all()
    assert (await db_session.scalars(select(Transaction))).all() == []


async def test_balance_always_has_two_decimals(
    client: AsyncClient, auth_headers: dict[str, str]
) -> None:
    created = await _create(client, auth_headers)
    listed = (await client.get("/api/v1/accounts", headers=auth_headers)).json()[0]
    assert created["balance"] == listed["balance"] == "0.00"
