"""CSV import endpoint tests."""

from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1 import transactions as transactions_module
from app.models import Category
from app.services import categorization
from tests.conftest import register_and_login

URL = "/api/v1/transactions/import"
Headers = dict[str, str]

CSV = (
    "date,description,amount\n"
    "2026-03-01,Blue Bottle Coffee,-4.50\n"
    "2026-03-02,Grocery Store,-60.00\n"
    "2026-03-03,Salary,3000.00\n"
)


@pytest.fixture
async def account_id(client: AsyncClient, auth_headers: Headers) -> int:
    r = await client.post(
        "/api/v1/accounts", json={"name": "A", "type": "checking"}, headers=auth_headers
    )
    return int(r.json()["id"])


async def _import(
    client: AsyncClient, headers: Headers, account_id: int, content: str | bytes = CSV, **form: Any
) -> Any:
    data = {
        "account_id": str(account_id),
        **{k: str(v).lower() if isinstance(v, bool) else str(v) for k, v in form.items()},
    }
    raw = content.encode() if isinstance(content, str) else content
    return await client.post(
        URL, data=data, files={"file": ("bank.csv", raw, "text/csv")}, headers=headers
    )


async def _balance(client: AsyncClient, headers: Headers, account_id: int) -> Decimal:
    return Decimal(
        (await client.get(f"/api/v1/accounts/{account_id}", headers=headers)).json()["balance"]
    )


async def _count(client: AsyncClient, headers: Headers) -> int:
    return int((await client.get("/api/v1/transactions", headers=headers)).json()["total"])


async def test_requires_auth(client: AsyncClient) -> None:
    r = await client.post(
        URL, data={"account_id": "1"}, files={"file": ("a.csv", b"x", "text/csv")}
    )
    assert r.status_code == 401


async def test_happy_path_updates_balance_and_metadata(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    r = await _import(client, auth_headers, account_id)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (
        body["total_rows"],
        body["imported"],
        body["skipped_duplicates"],
        body["error_count"],
    ) == (3, 3, 0, 0)
    assert await _balance(client, auth_headers, account_id) == Decimal("2935.50")
    first = (
        await client.get("/api/v1/transactions?sort_by=date&order=asc", headers=auth_headers)
    ).json()["items"][0]
    assert first["metadata"] == {"source": "csv"}
    assert first["is_income"] is False


async def test_dry_run_reports_without_writing(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    r = await _import(client, auth_headers, account_id, dry_run=True)
    assert (r.json()["imported"], r.json()["dry_run"]) == (3, True)
    assert await _count(client, auth_headers) == 0


async def test_reject_is_the_default_when_any_row_is_bad(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    bad = CSV + "nope,Broken,1.00\n"
    r = await _import(client, auth_headers, account_id, bad)
    assert r.status_code == 422
    body = r.json()
    assert (body["imported"], body["error_count"], body["errors"][0]["row"]) == (0, 1, 5)
    assert await _count(client, auth_headers) == 0


async def test_skip_imports_only_the_valid_rows(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    bad = CSV + "nope,Broken,1.00\n"
    r = await _import(client, auth_headers, account_id, bad, on_error="skip")
    assert r.status_code == 200
    assert (r.json()["imported"], r.json()["error_count"]) == (3, 1)
    assert await _count(client, auth_headers) == 3


async def test_errors_in_the_response_are_capped_but_counted(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    bad = "date,description,amount\n" + "bad,x,1\n" * 150
    r = await _import(client, auth_headers, account_id, bad)
    assert r.status_code == 422
    assert (r.json()["error_count"], len(r.json()["errors"])) == (150, 100)


async def test_reimporting_the_same_file_is_idempotent(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    await _import(client, auth_headers, account_id)
    again = (await _import(client, auth_headers, account_id)).json()
    assert (again["imported"], again["skipped_duplicates"]) == (0, 3)
    assert await _count(client, auth_headers) == 3


async def test_identical_rows_in_one_file_are_kept_until_already_present(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    two_coffees = "date,description,amount\n2026-03-01,Coffee,-4.00\n2026-03-01,Coffee,-4.00\n"
    first = (await _import(client, auth_headers, account_id, two_coffees)).json()
    assert first["imported"] == 2
    again = (await _import(client, auth_headers, account_id, two_coffees)).json()
    assert (again["imported"], again["skipped_duplicates"]) == (0, 2)

    three = two_coffees + "2026-03-01,Coffee,-4.00\n"
    third = (await _import(client, auth_headers, account_id, three)).json()
    assert (third["imported"], third["skipped_duplicates"]) == (1, 2)


async def test_overlap_with_manually_created_transactions(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    await client.post(
        "/api/v1/transactions",
        json={
            "account_id": account_id,
            "amount": "-60.00",
            "description": "Grocery Store",
            "date": "2026-03-02",
        },
        headers=auth_headers,
    )
    body = (await _import(client, auth_headers, account_id)).json()
    assert (body["imported"], body["skipped_duplicates"]) == (2, 1)


async def test_same_rows_in_a_different_account_are_not_duplicates(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    other = (
        await client.post(
            "/api/v1/accounts", json={"name": "B", "type": "savings"}, headers=auth_headers
        )
    ).json()["id"]
    await _import(client, auth_headers, account_id)
    assert (await _import(client, auth_headers, other)).json()["imported"] == 3


async def test_rules_categorize_imported_rows(
    client: AsyncClient, auth_headers: Headers, account_id: int, db_session: AsyncSession
) -> None:
    food = Category(name="Food")
    db_session.add(food)
    await db_session.commit()
    await client.post(
        "/api/v1/categorization-rules",
        json={"category_id": food.id, "pattern_type": "keyword", "pattern_value": "coffee"},
        headers=auth_headers,
    )
    other = await register_and_login(client, "other@example.com")
    await client.post(
        "/api/v1/categorization-rules",
        json={"category_id": food.id, "pattern_type": "keyword", "pattern_value": "salary"},
        headers=other,
    )

    body = (await _import(client, auth_headers, account_id)).json()
    assert body["categorized"] == 1
    items = (await client.get("/api/v1/transactions", headers=auth_headers)).json()["items"]
    by_desc = {t["description"]: t for t in items}
    assert (
        by_desc["Blue Bottle Coffee"]["category_id"],
        by_desc["Blue Bottle Coffee"]["category_source"],
    ) == (food.id, "rule")
    assert by_desc["Salary"]["category_id"] is None  # the other user's rule never applies


async def test_categorization_budget_exhaustion_is_reported_not_fatal(
    client: AsyncClient,
    auth_headers: Headers,
    account_id: int,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    food = Category(name="Food")
    db_session.add(food)
    await db_session.commit()
    await client.post(
        "/api/v1/categorization-rules",
        json={"category_id": food.id, "pattern_type": "keyword", "pattern_value": "coffee"},
        headers=auth_headers,
    )
    monkeypatch.setattr(categorization, "BULK_TIME_BUDGET_SECONDS", -1.0)
    body = (await _import(client, auth_headers, account_id)).json()
    assert (body["imported"], body["categorized"], body["categorization_truncated"]) == (3, 0, True)


async def test_other_users_or_unknown_account_is_404(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    other = await register_and_login(client, "other@example.com")
    assert (await _import(client, other, account_id)).status_code == 404
    assert (await _import(client, auth_headers, 9999)).status_code == 404


async def test_file_level_problems_are_422(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    assert (await _import(client, auth_headers, account_id, "foo,bar\n1,2\n")).status_code == 422
    assert (
        await _import(
            client, auth_headers, account_id, b"date,description,amount\n2026-03-01,caf\xe9,1\n"
        )
    ).status_code == 422
    assert (await _import(client, auth_headers, account_id, "")).status_code == 422
    r = await _import(client, auth_headers, account_id, on_error="explode")
    assert r.status_code == 422


async def test_oversized_file_is_413(
    client: AsyncClient, auth_headers: Headers, account_id: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(transactions_module, "MAX_UPLOAD_BYTES", 100)
    r = await _import(
        client, auth_headers, account_id, "date,description,amount\n" + "2026-03-01,x,1\n" * 50
    )
    assert r.status_code == 413


async def test_declared_content_length_is_rejected_before_parsing(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    headers = {**auth_headers, "content-length": str(50 * 1024 * 1024)}
    r = await client.post(URL, content=b"x", headers=headers)
    assert r.status_code == 413


async def test_chunked_upload_without_content_length_is_cut_off(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    async def body() -> Any:
        # Valid multipart framing, then 8 MB of file content that never ends. There is no
        # Content-Length because the body is streamed.
        crlf = bytes([13, 10])
        yield (
            b"--zz"
            + crlf
            + b'Content-Disposition: form-data; name="file"; filename="a.csv"'
            + crlf
            + b"Content-Type: text/csv"
            + crlf
            + crlf
        )
        for _ in range(8):
            yield b"x" * (1024 * 1024)

    r = await client.post(
        URL,
        content=body(),
        headers={**auth_headers, "content-type": "multipart/form-data; boundary=zz"},
    )
    assert r.status_code == 413
