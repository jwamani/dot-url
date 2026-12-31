"""Integration tests for the short-link HTTP API."""

from datetime import UTC, datetime, timedelta

import httpx

from tests.integration.conftest import LinkFactory, UserFactory


async def test_create_link(api_client: httpx.AsyncClient, user_factory: UserFactory) -> None:
    user = await user_factory()
    resp = await api_client.post(
        "/api/link",
        json={"original_url": "https://example.com/landing", "user_id": str(user.id)},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["id"]
    assert body["short_code"]
    assert body["original_url"] == "https://example.com/landing"
    assert body["click_count"] == 0
    assert body["user_id"] == str(user.id)


async def test_redirect(api_client: httpx.AsyncClient, link_factory: LinkFactory) -> None:
    link = await link_factory()
    resp = await api_client.get(f"/api/{link.short_code}")

    assert resp.status_code == 302
    assert resp.headers["location"] == "https://example.com"


async def test_redirect_missing_returns_404(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/api/missing")

    assert resp.status_code == 404
    assert resp.json()["error"]["code"] == "link_not_found"


async def test_redirect_expired_returns_410(
    api_client: httpx.AsyncClient, link_factory: LinkFactory
) -> None:
    link = await link_factory(expires_at=datetime.now(UTC) - timedelta(hours=1))
    resp = await api_client.get(f"/api/{link.short_code}")

    assert resp.status_code == 410
    assert resp.json()["error"]["code"] == "link_expired"


async def test_redirect_increments_clicks(
    api_client: httpx.AsyncClient, link_factory: LinkFactory
) -> None:
    link = await link_factory()
    assert (await api_client.get(f"/api/{link.short_code}")).status_code == 302

    stats = await api_client.get(f"/api/{link.short_code}/stats")
    assert stats.status_code == 200
    assert stats.json()["click_count"] == 1


async def test_stats(api_client: httpx.AsyncClient, link_factory: LinkFactory) -> None:
    link = await link_factory()
    resp = await api_client.get(f"/api/{link.short_code}/stats")

    assert resp.status_code == 200
    body = resp.json()
    assert body["original_url"] == "https://example.com"
    assert body["short_code"] == link.short_code
    assert body["click_count"] == 0


async def test_stats_missing_returns_404(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.get("/api/nonexistent-code/stats")
    assert resp.status_code == 404
