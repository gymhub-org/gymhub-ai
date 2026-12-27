"""HTTP client the AI server uses to reach the GymHub backend REST API.

The AI server never touches the database directly: chat history, memory,
rate-limit usage, the user profile and workout data are all read and written
through the backend, authenticated with the end user's JWT (passed per call,
since the AI server handles many users). Centralizing access here keeps the
business rules and validation in the backend.
"""

import sys
from pathlib import Path
from typing import Any

import settings

# The transport is shared with the other process; both folders sit next to ``shared/``.
sys.path.append(str(Path(__file__).resolve().parents[1] / "shared"))

from backend_transport import send  # noqa: E402

DEFAULT_TIMEOUT = 30.0


def _base_url() -> str:
    return settings.backend_url()


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def request(
    method: str,
    path: str,
    token: str,
    *,
    params: dict | None = None,
    json: dict | None = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> Any:
    """Perform an authenticated request and return parsed JSON (or None on 204).

    Raises ``httpx.HTTPStatusError`` on a non-2xx response so callers can map it
    to the right API error. Follows only same-origin GET redirects (FastAPI's
    trailing-slash 307) to avoid forwarding the user's token to another host.
    """
    resp = send(method, _base_url(), path, _headers(token), params=params, json=json, timeout=timeout)
    resp.raise_for_status()
    if resp.status_code == 204 or not resp.content:
        return None
    return resp.json()


def get(path: str, token: str, params: dict | None = None, timeout: float = DEFAULT_TIMEOUT) -> Any:
    return request("GET", path, token, params=params, timeout=timeout)


def post(path: str, token: str, json: dict | None = None, timeout: float = DEFAULT_TIMEOUT) -> Any:
    return request("POST", path, token, json=json, timeout=timeout)


def delete(path: str, token: str, timeout: float = DEFAULT_TIMEOUT) -> Any:
    return request("DELETE", path, token, timeout=timeout)
