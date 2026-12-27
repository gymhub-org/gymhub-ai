"""HTTP client used by the MCP tools to reach the GymHub backend REST API.

The MCP server never touches the database directly: every tool reads and writes
the user's data through the backend, authenticated with the user's JWT, which
the AI server injects in the ``GYMHUB_TOKEN`` environment variable. Centralizing
access here keeps validation and business rules in the backend and makes the
tools trivial to test (only this module talks to the network).
"""

import sys
from pathlib import Path
from typing import Any

import httpx

import settings

# The transport is shared with the other process; both folders sit next to ``shared/``.
sys.path.append(str(Path(__file__).resolve().parents[1] / "shared"))

from backend_transport import send  # noqa: E402

DEFAULT_TIMEOUT = 30.0

_RECONNECT = ("Google Health access must be renewed: ask the user to reconnect Google Health "
              "from the GymHub app (Settings).")

# Messages for the ``detail.code`` values the backend returns on health sync errors.
HEALTH_ERROR_MESSAGES = {
    "GOOGLE_HEALTH_REAUTH_REQUIRED": _RECONNECT,
    "GOOGLE_HEALTH_SCOPE_MISSING": (
        "Google Health is missing a required permission: ask the user to reconnect Google Health "
        "and accept all the requested permissions."),
    "GOOGLE_HEALTH_ACCOUNT_NOT_LINKED": "This Google account has no Google Health profile.",
    "GOOGLE_HEALTH_RATE_LIMITED": "Google Health rate limit reached. Try again in a few minutes.",
    "GOOGLE_HEALTH_UNAVAILABLE": "Google Health is temporarily unavailable. Try again later.",
    "GOOGLE_HEALTH_REJECTED": "Google Health rejected the request.",
    "GOOGLE_HEALTH_RESPONSE_INVALID": "Google Health returned an invalid response.",
}
_RECONNECT_CODES = {"GOOGLE_HEALTH_REAUTH_REQUIRED", "GOOGLE_HEALTH_SCOPE_MISSING"}


def _health_error(exc: "httpx.HTTPStatusError") -> dict | None:
    """Translate a backend ``detail.code`` health error into a clear envelope, if it is one."""
    try:
        detail = exc.response.json().get("detail")
    except Exception:
        return None
    code = detail.get("code") if isinstance(detail, dict) else None
    if code not in HEALTH_ERROR_MESSAGES:
        return None
    out = {
        "error": f"backend HTTP {exc.response.status_code}",
        "code": code,
        "message": HEALTH_ERROR_MESSAGES[code],
    }
    if code in _RECONNECT_CODES:
        out["reconnect_required"] = True
    return out


def _base_url() -> str:
    return settings.backend_url()


def _headers() -> dict:
    return {"Authorization": f"Bearer {settings.gymhub_token()}"}


def _request(method: str, path: str, *, params: dict | None = None, json: dict | None = None,
             timeout: float = DEFAULT_TIMEOUT) -> Any:
    """Perform an authenticated request and return parsed JSON.

    On any HTTP or transport error returns ``{"error": ...}`` so the tools
    degrade gracefully instead of raising into the model's tool loop.
    """
    try:
        resp = send(method, _base_url(), path, _headers(), params=params, json=json, timeout=timeout)
        resp.raise_for_status()
        if resp.status_code == 204 or not resp.content:
            return {}
        return resp.json()
    except httpx.HTTPStatusError as exc:
        translated = _health_error(exc)
        if translated:
            return translated
        return {"error": f"backend HTTP {exc.response.status_code}", "detail": exc.response.text}
    except Exception as exc:  # network errors, timeouts, JSON decode
        return {"error": str(exc)}


def get(path: str, params: dict | None = None, timeout: float = DEFAULT_TIMEOUT) -> Any:
    return _request("GET", path, params=params, timeout=timeout)


def post(path: str, json: dict | None = None, params: dict | None = None, timeout: float = DEFAULT_TIMEOUT) -> Any:
    return _request("POST", path, params=params, json=json, timeout=timeout)


def put(path: str, json: dict | None = None, timeout: float = DEFAULT_TIMEOUT) -> Any:
    return _request("PUT", path, json=json, timeout=timeout)


def delete(path: str, timeout: float = DEFAULT_TIMEOUT) -> Any:
    return _request("DELETE", path, timeout=timeout)


def is_error(data) -> bool:
    """True when a client call returned an error envelope."""
    return isinstance(data, dict) and "error" in data
