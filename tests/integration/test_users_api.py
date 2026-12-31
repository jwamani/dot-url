"""Integration tests for the users HTTP API."""

import asyncio

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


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


async def test_simultaneous_signups_create_one_user(api_client: httpx.AsyncClient) -> None:
    payload = {"email": "a@b.com", "password": "password123"}
    responses = await asyncio.gather(
        *(api_client.post("/api/users", json=payload) for _ in range(5))
    )

    assert sorted(resp.status_code for resp in responses) == [200, 409, 409, 409, 409]


async def test_no_secret_is_stored(api_client: httpx.AsyncClient, db_session: AsyncSession) -> None:
    resp = await api_client.post("/api/users", json={"email": "a@b.com", "password": "password123"})

    row = (await db_session.execute(text("SELECT password_hash, users::text FROM users"))).one()
    assert row[0].startswith("$argon2id$")
    assert "password123" not in row[1]
    assert resp.json()["api_key"] not in row[1]
