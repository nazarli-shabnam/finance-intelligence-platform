"""Categorization rule endpoint tests."""

from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Category
from tests.conftest import register_and_login

URL = "/api/v1/categorization-rules"
Headers = dict[str, str]


@pytest.fixture
async def category_id(db_session: AsyncSession) -> int:
    cat = Category(name="Food")
    db_session.add(cat)
    await db_session.commit()
    return cat.id


def body(category_id: int, **over: Any) -> dict[str, Any]:
    return {
        "category_id": category_id,
        "pattern_type": "keyword",
        "pattern_value": "coffee",
        **over,
    }


async def _create(
    client: AsyncClient, headers: Headers, category_id: int, **over: Any
) -> dict[str, Any]:
    r = await client.post(URL, json=body(category_id, **over), headers=headers)
    assert r.status_code == 201, r.text
    return r.json()  # type: ignore[no-any-return]


async def test_requires_auth(client: AsyncClient) -> None:
    assert (await client.get(URL)).status_code == 401
    assert (await client.post(URL, json={})).status_code == 401


async def test_crud_round_trip(
    client: AsyncClient, auth_headers: Headers, category_id: int
) -> None:
    rule = await _create(client, auth_headers, category_id, priority=5)
    assert (rule["pattern_type"], rule["priority"], rule["is_active"]) == ("keyword", 5, True)
    url = f"{URL}/{rule['id']}"

    assert (await client.get(url, headers=auth_headers)).json()["pattern_value"] == "coffee"

    r = await client.patch(
        url, json={"pattern_value": "latte", "is_active": False}, headers=auth_headers
    )
    assert (r.json()["pattern_value"], r.json()["is_active"]) == ("latte", False)

    assert (await client.delete(url, headers=auth_headers)).status_code == 204
    assert (await client.get(url, headers=auth_headers)).status_code == 404


@pytest.mark.parametrize(
    "bad",
    [
        {"pattern_type": "regex", "pattern_value": "(unclosed"},
        {"pattern_type": "amount", "pattern_value": "abc"},
        {"pattern_type": "amount", "pattern_value": "20..10"},
        {"pattern_type": "keyword", "pattern_value": "   "},
        {"pattern_type": "fuzzy"},
        {"pattern_value": "x" * 201},
        {"priority": 5000},
    ],
)
async def test_create_rejects_invalid_rules(
    client: AsyncClient, auth_headers: Headers, category_id: int, bad: dict[str, Any]
) -> None:
    r = await client.post(URL, json=body(category_id, **bad), headers=auth_headers)
    assert r.status_code == 422


async def test_patch_revalidates_against_resulting_type(
    client: AsyncClient, auth_headers: Headers, category_id: int
) -> None:
    rule = await _create(client, auth_headers, category_id, pattern_value="coffee")
    url = f"{URL}/{rule['id']}"
    # "coffee" is a fine keyword but not a valid amount range.
    assert (
        await client.patch(url, json={"pattern_type": "amount"}, headers=auth_headers)
    ).status_code == 422
    ok = await client.patch(
        url, json={"pattern_type": "amount", "pattern_value": "1..2"}, headers=auth_headers
    )
    assert ok.status_code == 200
    assert (
        await client.patch(url, json={"priority": None}, headers=auth_headers)
    ).status_code == 422


async def test_category_must_be_visible(
    client: AsyncClient, auth_headers: Headers, category_id: int
) -> None:
    other = await register_and_login(client, "other@example.com")
    theirs = (
        await client.post("/api/v1/categories", json={"name": "Private"}, headers=other)
    ).json()
    r = await client.post(URL, json=body(theirs["id"]), headers=auth_headers)
    assert r.status_code == 404

    rule = await _create(client, auth_headers, category_id)
    r = await client.patch(
        f"{URL}/{rule['id']}", json={"category_id": theirs["id"]}, headers=auth_headers
    )
    assert r.status_code == 404


async def test_other_users_rules_are_invisible(
    client: AsyncClient, auth_headers: Headers, category_id: int
) -> None:
    rule = await _create(client, auth_headers, category_id)
    other = await register_and_login(client, "other@example.com")
    url = f"{URL}/{rule['id']}"
    assert (await client.get(url, headers=other)).status_code == 404
    assert (await client.patch(url, json={"priority": 1}, headers=other)).status_code == 404
    assert (await client.delete(url, headers=other)).status_code == 404
    assert (await client.get(URL, headers=other)).json() == []


async def test_list_is_in_evaluation_order(
    client: AsyncClient, auth_headers: Headers, category_id: int
) -> None:
    low = await _create(client, auth_headers, category_id, pattern_value="a", priority=0)
    high = await _create(client, auth_headers, category_id, pattern_value="b", priority=10)
    tie = await _create(client, auth_headers, category_id, pattern_value="c", priority=0)
    ids = [r["id"] for r in (await client.get(URL, headers=auth_headers)).json()]
    assert ids == [high["id"], low["id"], tie["id"]]


async def test_rule_count_is_capped_per_user(
    client: AsyncClient,
    auth_headers: Headers,
    category_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.v1 import categorization_rules

    monkeypatch.setattr(categorization_rules, "MAX_RULES_PER_USER", 2)
    await _create(client, auth_headers, category_id, pattern_value="a")
    await _create(client, auth_headers, category_id, pattern_value="b")
    r = await client.post(URL, json=body(category_id, pattern_value="c"), headers=auth_headers)
    assert r.status_code == 409

    other = await register_and_login(client, "other@example.com")
    assert (
        await client.post(URL, json=body(category_id, pattern_value="a"), headers=other)
    ).status_code == 201


async def test_regex_rule_count_is_capped_on_create_and_patch(
    client: AsyncClient,
    auth_headers: Headers,
    category_id: int,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.api.v1 import categorization_rules

    monkeypatch.setattr(categorization_rules, "MAX_REGEX_RULES_PER_USER", 1)
    await _create(client, auth_headers, category_id, pattern_type="regex", pattern_value="a+")
    regex_body = body(category_id, pattern_type="regex", pattern_value="b+")
    assert (await client.post(URL, json=regex_body, headers=auth_headers)).status_code == 409

    keyword = await _create(client, auth_headers, category_id, pattern_value="plain")
    r = await client.patch(
        f"{URL}/{keyword['id']}",
        json={"pattern_type": "regex", "pattern_value": "c+"},
        headers=auth_headers,
    )
    assert r.status_code == 409
    # Editing an existing regex rule is not "adding" one.
    rules = (await client.get(URL, headers=auth_headers)).json()
    existing = next(x for x in rules if x["pattern_type"] == "regex")
    r = await client.patch(
        f"{URL}/{existing['id']}", json={"pattern_value": "z+"}, headers=auth_headers
    )
    assert r.status_code == 200
