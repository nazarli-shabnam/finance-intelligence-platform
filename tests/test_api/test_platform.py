"""Cross-cutting behaviour: request ids, access logs, error shape, rate limits, token edge cases."""

import logging
from collections.abc import AsyncIterator

import pytest
from fastapi import APIRouter
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.core.rate_limit import reset_counters
from app.core.security import create_access_token
from app.main import app
from app.models import User
from tests.conftest import register_and_login

ME = "/api/v1/auth/me"
LOGIN = "/api/v1/auth/login"


@pytest.fixture
async def rate_limits(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    await reset_counters()
    monkeypatch.setattr(settings, "RATE_LIMIT_ENABLED", True)
    yield
    await reset_counters()


async def test_every_response_has_a_request_id(client: AsyncClient) -> None:
    first = await client.get("/api/v1/health")
    second = await client.get("/api/v1/health")
    assert first.headers["x-request-id"] != second.headers["x-request-id"]
    assert (await client.get("/api/v1/nope")).headers["x-request-id"]


async def test_safe_incoming_request_id_is_kept_and_unsafe_one_replaced(
    client: AsyncClient,
) -> None:
    kept = await client.get("/api/v1/health", headers={"X-Request-ID": "trace-123"})
    assert kept.headers["x-request-id"] == "trace-123"
    replaced = await client.get("/api/v1/health", headers={"X-Request-ID": "bad id\twith spaces"})
    assert replaced.headers["x-request-id"] != "bad id\twith spaces"


async def test_access_log_has_method_path_status_but_no_query_string(
    client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="app.request"):
        await client.get("/api/v1/health?secret=hunter2", headers={"X-Request-ID": "abc"})
    line = next(r.getMessage() for r in caplog.records if r.name == "app.request")
    assert "GET /api/v1/health -> 200" in line
    assert "[abc]" in line
    assert "hunter2" not in line


@pytest.fixture
async def crashing_client() -> AsyncIterator[AsyncClient]:
    router = APIRouter()

    @router.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret internal detail")

    app.include_router(router, prefix="/__test")
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    try:
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            yield ac
    finally:
        app.router.routes.pop()


async def test_unhandled_errors_return_a_generic_body_with_the_request_id(
    crashing_client: AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.ERROR, logger="app.request"):
        r = await crashing_client.get("/__test/boom", headers={"X-Request-ID": "req-1"})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error", "request_id": "req-1"}
    assert "secret internal detail" not in r.text
    assert any("req-1" in rec.getMessage() and rec.exc_info for rec in caplog.records)


async def test_auth_endpoints_are_limited_per_client(
    client: AsyncClient, rate_limits: None
) -> None:
    codes = [
        (await client.post(LOGIN, data={"username": "a@example.com", "password": "x"})).status_code
        for _ in range(12)
    ]
    assert codes[:10] == [401] * 10
    assert codes[10:] == [429, 429]
    blocked = await client.post(LOGIN, data={"username": "a@example.com", "password": "x"})
    assert 1 <= int(blocked.headers["retry-after"]) <= 60
    assert "Rate limit exceeded" in blocked.json()["detail"]
    assert blocked.json()["request_id"] == blocked.headers["x-request-id"]


async def test_other_routes_have_a_higher_default_limit_and_health_is_exempt(
    client: AsyncClient, rate_limits: None
) -> None:
    for _ in range(130):  # default is 120/minute, but the health check is exempt
        assert (await client.get("/api/v1/health")).status_code == 200
    codes = {(await client.get(ME)).status_code for _ in range(125)}
    assert codes == {401, 429}


async def test_token_with_a_non_numeric_subject_is_rejected(client: AsyncClient) -> None:
    token = create_access_token({"sub": "not-a-number"})
    r = await client.get(ME, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


async def test_deactivated_user_is_rejected(client: AsyncClient, db_session: AsyncSession) -> None:
    headers = await register_and_login(client, "gone@example.com")
    user = await db_session.get(User, 1)
    assert user is not None
    user.is_active = False
    await db_session.commit()
    assert (await client.get(ME, headers=headers)).status_code == 401
