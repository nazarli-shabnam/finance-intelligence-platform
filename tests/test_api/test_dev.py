"""Development-only endpoint tests."""

import pytest
from httpx import AsyncClient

from app.config import settings

URL = "/api/v1/dev/mock-data"
Headers = dict[str, str]


async def _account(client: AsyncClient, headers: Headers) -> int:
    r = await client.post(
        "/api/v1/accounts", json={"name": "A", "type": "checking"}, headers=headers
    )
    return int(r.json()["id"])


async def test_closed_unless_environment_is_development(
    client: AsyncClient, auth_headers: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    account_id = await _account(client, auth_headers)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    assert (
        await client.post(URL, json={"account_id": account_id}, headers=auth_headers)
    ).status_code == 404


async def test_creates_requested_number_of_transactions(
    client: AsyncClient, auth_headers: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    account_id = await _account(client, auth_headers)
    r = await client.post(URL, json={"account_id": account_id, "count": 50}, headers=auth_headers)
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == 50
    total = (await client.get("/api/v1/transactions", headers=auth_headers)).json()["total"]
    assert total == 50


@pytest.mark.parametrize("count", [0, 5001])
async def test_count_is_bounded(
    client: AsyncClient, auth_headers: Headers, monkeypatch: pytest.MonkeyPatch, count: int
) -> None:
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    account_id = await _account(client, auth_headers)
    r = await client.post(
        URL, json={"account_id": account_id, "count": count}, headers=auth_headers
    )
    assert r.status_code == 422


async def test_foreign_account_is_404(
    client: AsyncClient, auth_headers: Headers, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.conftest import register_and_login

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    other = await register_and_login(client, "other@example.com")
    theirs = await _account(client, other)
    assert (
        await client.post(URL, json={"account_id": theirs}, headers=auth_headers)
    ).status_code == 404
