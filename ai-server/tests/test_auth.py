"""Tests for the AI server auth dependency (JWT decode + /auth/me resolution)."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from jose import jwt

import backend_client
from auth import get_current_user
from chat_prompt import system_prompt

SECRET_KEY = "test-secret-key-for-testing"


def _token(sub="testuser@example.com"):
    payload = {"exp": datetime.now(timezone.utc) + timedelta(hours=1)}
    if sub is not None:
        payload["sub"] = sub
    return jwt.encode(payload, SECRET_KEY, algorithm="HS256")


@pytest.mark.asyncio
async def test_token_without_sub_rejected(async_client):
    resp = await async_client.get(
        "/chat/history", headers={"Authorization": f"Bearer {_token(sub=None)}"}
    )
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_backend_unavailable_returns_502(async_client, test_user):
    """If /auth/me errors at transport level, the dependency reports 502."""
    with patch.object(backend_client, "get", side_effect=httpx.ConnectError("down")):
        resp = await async_client.get("/chat/history", headers=test_user["headers"])
    assert resp.status_code == 502


@pytest.mark.asyncio
async def test_user_not_found_returns_401(async_client, test_user, fake_backend):
    """A valid token whose user the backend cannot resolve yields 401."""
    fake_backend.user = {}  # /auth/me returns no id
    resp = await async_client.get("/chat/history", headers=test_user["headers"])
    assert resp.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, "", "   "])
async def test_a_user_without_a_name_is_greeted_without_one(fake_backend, stored):
    """The ``sub`` of the token is an account id: it must never stand in for a name."""
    fake_backend.user = {"id": "user-1", "name": stored}
    user = await get_current_user(SimpleNamespace(headers={}), _token(sub="3f0c9a2e-account-id"))

    prompt = system_prompt(user.name, memories=[{"key": "goal", "value": "strength"}])

    assert "account-id" not in prompt and "user-1" not in prompt
    assert "You are GymChat, the user's personal fitness assistant." in prompt
    assert "greet them without one" in prompt
    assert "Remembered information about the user:" in prompt
