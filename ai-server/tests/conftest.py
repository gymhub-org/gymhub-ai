"""Test configuration and fixtures for the ai-server test suite.

The AI server no longer touches a database: every data access goes through the
backend REST API via ``backend_client``. Tests replace that module's functions
with an in-memory fake, so no DB or live backend is needed.
"""

import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from jose import jwt

# Env vars must be set before importing modules that read them at import time
# (auth.py raises if SECRET_KEY is missing).
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-testing")
os.environ.setdefault("BACKEND_URL", "http://localhost:8000")
os.environ.setdefault("GEMINI_API_KEY", "test-key")

_AI_SERVER_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _AI_SERVER_DIR not in sys.path:
    sys.path.insert(0, _AI_SERVER_DIR)

import backend_client as _backend_client  # noqa: E402
from main import app  # noqa: E402

SECRET_KEY = "test-secret-key-for-testing"
ALGORITHM = "HS256"


class FakeBackend:
    """In-memory stand-in for the backend REST API used by the AI server."""

    def __init__(self):
        self.history: list[dict] = []
        self.memories: list[dict] = []
        self.usage_count = 0
        self.usage_limit = 5
        self.is_root = False
        # Seconds each backend call takes, to make race conditions reproducible.
        self.latency = 0.0
        # When set, ``POST /assistant/history`` answers with this HTTP status.
        self.history_post_status: int | None = None
        self.user = {"id": "user-1", "name": "Test User", "is_root": 0}
        self.workouts: list[dict] = []
        # Purpose -> granted. ``None`` makes the endpoint answer 404, as a backend without it would.
        self.consents: dict[str, bool] | None = {"health_sync": True, "ai_chat": True, "ai_health_data": True}

    def get(self, path, token, params=None, timeout=30.0):
        time.sleep(self.latency)
        if path == "/users/me/consents":
            if self.consents is None:
                request = httpx.Request("GET", f"http://backend{path}")
                raise httpx.HTTPStatusError(
                    "not found", request=request, response=httpx.Response(404, request=request)
                )
            return {"consents": [{"purpose": p, "granted": g} for p, g in self.consents.items()]}
        if path == "/auth/me":
            return self.user
        if path == "/assistant/history":
            return list(self.history)
        if path == "/assistant/memory":
            return list(self.memories)
        if path == "/assistant/usage":
            return {
                "used": self.usage_count,
                "limit": None if self.is_root else self.usage_limit,
                "reset_at": None,
                "is_root": self.is_root,
            }
        if path == "/workouts":
            # Like the backend: filtered by the date range, newest first.
            low, high = (params or {}).get("start_date"), (params or {}).get("end_date")
            found = [
                w for w in self.workouts
                if (not low or w.get("start_time", "") >= low) and (not high or w.get("start_time", "") <= high)
            ]
            return sorted(found, key=lambda w: w.get("start_time", ""), reverse=True)
        raise AssertionError(f"unexpected GET {path}")

    def post(self, path, token, json=None, timeout=30.0):
        time.sleep(self.latency)
        if path == "/assistant/history":
            if self.history_post_status is not None:
                request = httpx.Request("POST", f"http://backend{path}")
                raise httpx.HTTPStatusError(
                    "error", request=request,
                    response=httpx.Response(self.history_post_status, request=request),
                )
            self.history.append({k: json[k] for k in ("role", "content", "cards") if k in json})
            if json["role"] == "user":
                self.usage_count += 1
            return {"ok": True}
        if path == "/assistant/memory":
            for m in self.memories:
                if m["key"] == json["key"]:
                    m["value"] = json["value"]
                    return m
            mem = {"id": str(uuid.uuid4()), "key": json["key"], "value": json["value"], "created_at": "now"}
            self.memories.append(mem)
            return mem
        raise AssertionError(f"unexpected POST {path}")

    def delete(self, path, token, timeout=30.0):
        if path == "/assistant/history":
            self.history.clear()
            return None
        if path.startswith("/assistant/memory/"):
            mid = path.rsplit("/", 1)[1]
            self.memories = [m for m in self.memories if m["id"] != mid]
            return None
        raise AssertionError(f"unexpected DELETE {path}")


@pytest.fixture
def fake_backend(monkeypatch):
    fb = FakeBackend()
    monkeypatch.setattr(_backend_client, "get", fb.get)
    monkeypatch.setattr(_backend_client, "post", fb.post)
    monkeypatch.setattr(_backend_client, "delete", fb.delete)
    return fb


@pytest.fixture
async def async_client(fake_backend):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        yield ac


@pytest.fixture
def test_user():
    """Return a valid JWT and auth headers for a standard (non-root) user."""
    email = "testuser@example.com"
    token = jwt.encode(
        {"sub": email, "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        SECRET_KEY,
        algorithm=ALGORITHM,
    )
    return {"email": email, "token": token, "headers": {"Authorization": f"Bearer {token}"}}
