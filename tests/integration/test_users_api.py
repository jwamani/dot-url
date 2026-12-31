"""Integration tests for the users HTTP API."""

import httpx


async def test_create_user(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.post("/api/users", json={"email": "a@b.com", "password": "password123"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["email"] == "a@b.com"
    assert body["is_active"] is True
    assert body["id"]
    assert body["api_key"].startswith("sk_")


async def test_create_user_duplicate_email_conflict(api_client: httpx.AsyncClient) -> None:
    payload = {"email": "a@b.com", "password": "password123"}
    assert (await api_client.post("/api/users", json=payload)).status_code == 200

    resp = await api_client.post("/api/users", json=payload)
    assert resp.status_code == 409
    assert resp.json()["error"]["code"] == "email_already_exists"


async def test_create_user_invalid_email(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.post(
        "/api/users", json={"email": "not-an-email", "password": "password123"}
    )
    assert resp.status_code == 422


async def test_create_user_short_password(api_client: httpx.AsyncClient) -> None:
    resp = await api_client.post("/api/users", json={"email": "a@b.com", "password": "short"})
    assert resp.status_code == 422
