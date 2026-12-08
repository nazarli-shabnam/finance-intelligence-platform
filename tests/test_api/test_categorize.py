"""Automatic categorization: on create, on edit, and the bulk endpoint."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category, CategorySource, Transaction
from tests.conftest import register_and_login

TXN = "/api/v1/transactions"
RULES = "/api/v1/categorization-rules"
Headers = dict[str, str]


@pytest.fixture
async def cats(db_session: AsyncSession) -> dict[str, int]:
    names = {"food": "Food", "transport": "Transport", "big": "Big spend"}
    rows = {key: Category(name=name) for key, name in names.items()}
    db_session.add_all(rows.values())
    await db_session.commit()
    return {key: c.id for key, c in rows.items()}


@pytest.fixture
async def account_id(client: AsyncClient, auth_headers: Headers) -> int:
    r = await client.post(
        "/api/v1/accounts", json={"name": "A", "type": "checking"}, headers=auth_headers
    )
    return int(r.json()["id"])


async def _rule(
    client: AsyncClient, headers: Headers, category_id: int, kind: str, value: str, **over: Any
) -> dict[str, Any]:
    r = await client.post(
        RULES,
        json={"category_id": category_id, "pattern_type": kind, "pattern_value": value, **over},
        headers=headers,
    )
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def _txn(
    client: AsyncClient,
    headers: Headers,
    account_id: int,
    description: str = "x",
    amount: str = "-5.00",
    **over: Any,
) -> dict[str, Any]:
    body = {
        "account_id": account_id,
        "amount": amount,
        "description": description,
        "date": "2026-03-01",
        **over,
    }
    r = await client.post(TXN, json=body, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def _fetch(client: AsyncClient, headers: Headers, txn_id: int) -> dict[str, Any]:
    return (await client.get(f"{TXN}/{txn_id}", headers=headers)).json()  # type: ignore[no-any-return]


# --- on create ------------------------------------------------------------------------------


async def test_rule_applies_on_create(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    txn = await _txn(client, auth_headers, account_id, "Blue Bottle Coffee")
    assert (txn["category_id"], txn["category_source"]) == (cats["food"], "rule")


async def test_no_matching_rule_leaves_uncategorized(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    txn = await _txn(client, auth_headers, account_id, "Gas station")
    assert (txn["category_id"], txn["category_source"]) == (None, None)


async def test_explicit_category_beats_rules_and_is_manual(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    txn = await _txn(client, auth_headers, account_id, "Coffee", category_id=cats["transport"])
    assert (txn["category_id"], txn["category_source"]) == (cats["transport"], "manual")


async def test_priority_and_inactive_rules_on_create(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee", priority=1)
    await _rule(client, auth_headers, cats["transport"], "keyword", "coffee", priority=9)
    await _rule(
        client, auth_headers, cats["big"], "keyword", "coffee", priority=99, is_active=False
    )
    txn = await _txn(client, auth_headers, account_id, "coffee")
    assert txn["category_id"] == cats["transport"]


async def test_amount_rule_on_create(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _rule(client, auth_headers, cats["big"], "amount", "..-500")
    assert (await _txn(client, auth_headers, account_id, amount="-900.00"))["category_id"] == cats[
        "big"
    ]
    assert (await _txn(client, auth_headers, account_id, amount="-9.00"))["category_id"] is None


async def test_other_users_rules_never_apply(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    other = await register_and_login(client, "other@example.com")
    await _rule(client, other, cats["food"], "keyword", "coffee")
    assert (await _txn(client, auth_headers, account_id, "coffee"))["category_id"] is None


# --- on edit ---------------------------------------------------------------------------------


async def test_patch_sets_manual_and_clearing_resets_source(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    txn = await _txn(client, auth_headers, account_id, "coffee")
    url = f"{TXN}/{txn['id']}"

    r = await client.patch(url, json={"category_id": cats["transport"]}, headers=auth_headers)
    assert (r.json()["category_id"], r.json()["category_source"]) == (cats["transport"], "manual")

    r = await client.patch(url, json={"category_id": None}, headers=auth_headers)
    assert (r.json()["category_id"], r.json()["category_source"]) == (None, None)


async def test_editing_description_does_not_rerun_rules(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    txn = await _txn(client, auth_headers, account_id, "coffee")
    r = await client.patch(
        f"{TXN}/{txn['id']}", json={"description": "bus ticket"}, headers=auth_headers
    )
    assert r.json()["category_id"] == cats["food"]
    assert r.json()["category_source"] == "rule"


# --- bulk ------------------------------------------------------------------------------------


async def _bulk(client: AsyncClient, headers: Headers, **body: Any) -> dict[str, Any]:
    r = await client.post(f"{TXN}/categorize", json=body, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_bulk_categorizes_only_uncategorized_by_default(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    a = await _txn(client, auth_headers, account_id, "coffee one")
    b = await _txn(client, auth_headers, account_id, "coffee two", category_id=cats["transport"])
    c = await _txn(client, auth_headers, account_id, "bus")
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")

    result = await _bulk(client, auth_headers)
    assert (result["considered"], result["matched"], result["updated"]) == (2, 1, 1)
    assert result["dry_run"] is False
    assert result["sample"] == [
        {
            "transaction_id": a["id"],
            "category_id": cats["food"],
            "rule_id": result["sample"][0]["rule_id"],
        }
    ]

    assert (await _fetch(client, auth_headers, a["id"]))["category_source"] == "rule"
    assert (await _fetch(client, auth_headers, b["id"]))["category_id"] == cats[
        "transport"
    ]  # manual
    assert (await _fetch(client, auth_headers, c["id"]))["category_id"] is None


async def test_dry_run_reports_but_writes_nothing(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    a = await _txn(client, auth_headers, account_id, "coffee")
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    result = await _bulk(client, auth_headers, dry_run=True)
    assert (result["matched"], result["updated"], result["dry_run"]) == (1, 1, True)
    assert (await _fetch(client, auth_headers, a["id"]))["category_id"] is None


async def test_include_rule_assigned_reapplies_changed_rules_but_never_manual(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    old_rule = await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    by_rule = await _txn(client, auth_headers, account_id, "coffee")
    manual = await _txn(client, auth_headers, account_id, "coffee", category_id=cats["big"])
    await client.patch(
        f"{RULES}/{old_rule['id']}", json={"category_id": cats["transport"]}, headers=auth_headers
    )

    untouched = await _bulk(client, auth_headers)  # default scope ignores rule-assigned rows
    assert untouched["updated"] == 0

    result = await _bulk(client, auth_headers, include_rule_assigned=True)
    assert result["updated"] == 1
    assert (await _fetch(client, auth_headers, by_rule["id"]))["category_id"] == cats["transport"]
    assert (await _fetch(client, auth_headers, manual["id"]))["category_id"] == cats["big"]


async def test_bulk_filters_and_ownership(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    second = (
        await client.post(
            "/api/v1/accounts", json={"name": "B", "type": "savings"}, headers=auth_headers
        )
    ).json()["id"]
    in_a = await _txn(client, auth_headers, account_id, "coffee", date="2026-01-05")
    in_b = await _txn(client, auth_headers, second, "coffee", date="2026-01-05")
    late = await _txn(client, auth_headers, account_id, "coffee", date="2026-06-01")
    other = await register_and_login(client, "other@example.com")
    other_acc = (
        await client.post("/api/v1/accounts", json={"name": "O", "type": "checking"}, headers=other)
    ).json()["id"]
    theirs = await _txn(client, other, other_acc, "coffee")
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")

    result = await _bulk(client, auth_headers, account_id=account_id, date_to="2026-03-01")
    assert result["updated"] == 1
    assert (await _fetch(client, auth_headers, in_a["id"]))["category_id"] == cats["food"]
    assert (await _fetch(client, auth_headers, in_b["id"]))["category_id"] is None
    assert (await _fetch(client, auth_headers, late["id"]))["category_id"] is None
    assert (await _fetch(client, other, theirs["id"]))["category_id"] is None

    assert (
        await client.post(f"{TXN}/categorize", json={"account_id": other_acc}, headers=auth_headers)
    ).status_code == 404
    bad = {"date_from": "2026-05-01", "date_to": "2026-01-01"}
    assert (
        await client.post(f"{TXN}/categorize", json=bad, headers=auth_headers)
    ).status_code == 422


async def test_bulk_without_rules_is_a_no_op(
    client: AsyncClient, auth_headers: Headers, account_id: int
) -> None:
    await _txn(client, auth_headers, account_id, "coffee")
    result = await _bulk(client, auth_headers)
    assert (result["considered"], result["matched"], result["updated"], result["sample"]) == (
        0,
        0,
        0,
        [],
    )


async def test_bulk_handles_more_than_one_chunk(
    client: AsyncClient,
    auth_headers: Headers,
    account_id: int,
    cats: dict[str, int],
    db_session: AsyncSession,
) -> None:
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    db_session.add_all(
        Transaction(
            account_id=account_id,
            amount=Decimal("-3.00"),
            description=f"coffee {i}" if i % 2 == 0 else f"bus {i}",
            date=date(2026, 1, 1),
        )
        for i in range(1200)
    )
    await db_session.commit()

    result = await _bulk(client, auth_headers)
    assert (result["considered"], result["matched"], result["updated"]) == (1200, 600, 600)
    assert len(result["sample"]) == 20
    rows = (
        await db_session.scalars(select(Transaction).where(Transaction.category_id == cats["food"]))
    ).all()
    assert len(rows) == 600
    assert {r.category_source for r in rows} == {CategorySource.RULE}


async def test_bulk_stops_at_time_budget_and_can_be_resumed(
    client: AsyncClient,
    auth_headers: Headers,
    account_id: int,
    cats: dict[str, int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import categorization

    await _txn(client, auth_headers, account_id, "coffee")  # created before the rule exists
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")

    monkeypatch.setattr(categorization, "BULK_TIME_BUDGET_SECONDS", -1.0)  # already expired
    cut_off = await _bulk(client, auth_headers)
    assert cut_off["truncated"] is True
    assert cut_off["updated"] == 0

    monkeypatch.undo()
    resumed = await _bulk(client, auth_headers)
    assert (resumed["truncated"], resumed["updated"]) == (False, 1)


async def test_bulk_date_range_limits_which_transactions_are_considered(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    old = await _txn(client, auth_headers, account_id, "coffee early", date="2026-01-10")
    inside = await _txn(client, auth_headers, account_id, "coffee inside", date="2026-02-10")
    late = await _txn(client, auth_headers, account_id, "coffee late", date="2026-03-10")
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    # Creating the rule does not touch existing rows; only the bulk run does, and only in range.
    result = await _bulk(client, auth_headers, date_from="2026-02-01", date_to="2026-02-28")
    assert result["updated"] == 1
    assert (await _fetch(client, auth_headers, inside["id"]))["category_id"] == cats["food"]
    assert (await _fetch(client, auth_headers, old["id"]))["category_id"] is None
    assert (await _fetch(client, auth_headers, late["id"]))["category_id"] is None


async def test_reapplying_an_unchanged_rule_updates_nothing(
    client: AsyncClient, auth_headers: Headers, account_id: int, cats: dict[str, int]
) -> None:
    await _txn(client, auth_headers, account_id, "coffee")
    await _rule(client, auth_headers, cats["food"], "keyword", "coffee")
    first = await _bulk(client, auth_headers)
    again = await _bulk(client, auth_headers, include_rule_assigned=True)
    assert (first["updated"], again["matched"], again["updated"]) == (1, 1, 0)
