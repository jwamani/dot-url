"""Integration tests for the short-link HTTP API."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from tests.integration.conftest import LinkFactory

LANDING = {"original_url": "https://example.com/landing"}


async def _sign_up(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    """Register a user and return the headers that authenticate them."""
    resp = await client.post("/api/users", json={"email": email, "password": "password123"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['api_key']}"}


async def test_created_link_belongs_to_the_key_owner(
    api_client: httpx.AsyncClient, write_clicks: Callable[[], Awaitable[None]]
) -> None:
    owner = await _sign_up(api_client, "owner@example.com")

    created = await api_client.post("/api/link", json=LANDING, headers=owner)
    assert created.status_code == 201
    assert created.json()["original_url"] == LANDING["original_url"]
    assert created.json()["user_id"]
    code = created.json()["short_code"]

    redirect = await api_client.get(f"/api/{code}")
    assert redirect.status_code == 302
    assert redirect.headers["location"] == LANDING["original_url"]

    await write_clicks()
    stats = await api_client.get(f"/api/{code}/stats", headers=owner)
    assert stats.status_code == 200
    assert stats.json()["short_code"] == code
    assert stats.json()["click_count"] == 1


async def test_stats_are_hidden_from_other_users(api_client: httpx.AsyncClient) -> None:
    owner = await _sign_up(api_client, "owner@example.com")
    other = await _sign_up(api_client, "other@example.com")
    created = await api_client.post("/api/link", json=LANDING, headers=owner)

    resp = await api_client.get(f"/api/{created.json()['short_code']}/stats", headers=other)

    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "link_not_found"


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer sk_test_wrong"}])
@pytest.mark.parametrize(("method", "path"), [("POST", "/api/link"), ("GET", "/api/abc123/stats")])
async def test_private_routes_need_a_valid_key(
    api_client: httpx.AsyncClient, method: str, path: str, headers: dict[str, str]
) -> None:
    resp = await api_client.request(method, path, json=LANDING, headers=headers)

    assert resp.status_code == 401
    assert resp.headers["www-authenticate"] == "Bearer"
    assert resp.json()["error"]["code"] == "invalid_api_key"


async def test_deactivated_user_is_rejected(
    api_client: httpx.AsyncClient, db_session: AsyncSession
) -> None:
    owner = await _sign_up(api_client, "owner@example.com")
    await db_session.execute(text("UPDATE users SET is_active = FALSE"))
    await db_session.commit()

    assert (await api_client.post("/api/link", json=LANDING, headers=owner)).status_code == 401


async def test_redirect_missing_returns_404(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/api/missing")

    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "link_not_found"


async def test_redirect_deactivated_returns_404(
    api_client: httpx.AsyncClient, link_factory: LinkFactory, db_session: AsyncSession
) -> None:
    link = await link_factory()
    await db_session.execute(text("UPDATE short_links SET is_active = FALSE"))
    await db_session.commit()

    assert (await api_client.get(f"/api/{link.short_code}")).status_code == 404


async def test_redirect_expired_returns_410(
    api_client: httpx.AsyncClient, link_factory: LinkFactory
) -> None:
    link = await link_factory(expires_at=datetime.now(UTC) - timedelta(hours=1))
    resp = await api_client.get(f"/api/{link.short_code}")

    assert resp.status_code == 410
    assert resp.json()["error"]["code"] == "link_expired"


@pytest.mark.parametrize("code", ["%00", "a" * 500, "sp%20ace", "%F0%9F%98%80"])
async def test_impossible_codes_return_404(api_client: httpx.AsyncClient, code: str) -> None:
    assert (await api_client.get(f"/api/{code}")).status_code == 404


async def test_links_are_listed_in_pages(api_client: httpx.AsyncClient) -> None:
    owner = await _sign_up(api_client, "owner@example.com")
    other = await _sign_up(api_client, "other@example.com")
    created = []
    for _ in range(3):
        response = await api_client.post("/api/link", json=LANDING, headers=owner)
        created.append(response.json()["short_code"])

    first = (await api_client.get("/api/link?limit=2", headers=owner)).json()
    # A link added meanwhile must not push others onto the next page a second time.
    await api_client.post("/api/link", json=LANDING, headers=owner)
    query = {"limit": 2, "cursor": first["next_cursor"]}
    second = (await api_client.get("/api/link", params=query, headers=owner)).json()

    assert [link["short_code"] for link in first["links"]] == [created[2], created[1]]
    assert [link["short_code"] for link in second["links"]] == [created[0]]
    assert second["next_cursor"] is None
    assert (await api_client.get("/api/link", headers=other)).json() == {
        "links": [],
        "next_cursor": None,
    }


async def test_listing_needs_a_key_and_valid_parameters(api_client: httpx.AsyncClient) -> None:
    owner = await _sign_up(api_client, "owner@example.com")

    assert (await api_client.get("/api/link")).status_code == 401
    assert (await api_client.get("/api/link?limit=101", headers=owner)).status_code == 422
    wrong = await api_client.get("/api/link?cursor=nonsense", headers=owner)
    assert wrong.status_code == 400
    assert wrong.json()["error"]["code"] == "invalid_cursor"
