"""Integration tests for the short-link HTTP API."""


async def test_create_link(api_client, user_factory):
    user = await user_factory()
    resp = await api_client.post(
        "/api/link",
        json={"original_url": "https://example.com/landing", "user_id": str(user.id)},
    )

    assert resp.status_code == 201
    body = resp.json()
    assert body["id"]
    assert body["original_url"] == "https://example.com/landing"
    assert body["click_count"] == 0
    assert body["user_id"] == str(user.id)


async def test_redirect(api_client, link_factory):
    link = await link_factory()
    resp = await api_client.get(f"/api/{link.short_code}")

    assert resp.status_code == 302
    assert resp.headers["location"] == "https://example.com"


async def test_redirect_missing_returns_home(api_client):
    resp = await api_client.get("/api/nonexistent-code")

    assert resp.status_code == 302
    assert resp.headers["location"] == "/"


async def test_redirect_increments_clicks(api_client, link_factory):
    link = await link_factory()
    assert (await api_client.get(f"/api/{link.short_code}")).status_code == 302

    stats = await api_client.get(f"/api/{link.short_code}/stats")
    assert stats.status_code == 200
    assert stats.json()["click_count"] == 1


async def test_stats(api_client, link_factory):
    link = await link_factory()
    resp = await api_client.get(f"/api/{link.short_code}/stats")

    assert resp.status_code == 200
    body = resp.json()
    assert body["original_url"] == "https://example.com"
    assert body["click_count"] == 0


async def test_stats_missing_returns_404(api_client):
    resp = await api_client.get("/api/nonexistent-code/stats")
    assert resp.status_code == 404