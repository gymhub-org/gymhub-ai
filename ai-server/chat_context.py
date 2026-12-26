"""What a chat turn reads from the backend: history, memories, usage, profile locale, recent workouts.

Sync httpx through ``backend_client``, called via ``asyncio.to_thread``. The AI server never reads or writes
the database directly. ``get_usage`` returns ``None`` on failure so the caller can fail closed; the other
loaders degrade to an empty value because the chat can still answer without them.
"""

import logging
from datetime import datetime, timedelta, timezone

import backend_client
from chat_prompt import SUPPORTED_LOCALES

logger = logging.getLogger(__name__)


def _read(token: str, path: str, what: str, default, params: dict | None = None):
    """``GET path`` for the chat; on any failure log ``what`` and return ``default``."""
    try:
        data = backend_client.get(path, token) if params is None else backend_client.get(path, token, params=params)
    except Exception as exc:
        logger.warning("Failed to load %s: %s", what, exc)
        return default
    return data or default


def load_history(token: str) -> list[dict]:
    return _read(token, "/assistant/history", "chat history", [])


def save_msg(token: str, role: str, content: str, cards: list[dict] | None = None) -> None:
    body: dict[str, object] = {"role": role, "content": content}
    if cards:
        body["cards"] = cards
    try:
        backend_client.post("/assistant/history", token, json=body)
    except Exception as exc:
        logger.warning("Failed to save chat message: %s", exc)


def get_usage(token: str) -> dict | None:
    """Read the user's rate-limit usage from the backend.

    Returns None when the backend cannot be reached so callers that enforce the
    limit can fail closed (503) instead of silently letting the request through.
    """
    try:
        return backend_client.get("/assistant/usage", token) or {}
    except Exception as exc:
        logger.warning("Failed to read chat usage: %s", exc)
        return None


def load_memories(token: str) -> list[dict]:
    return _read(token, "/assistant/memory", "memories", [])


def load_profile_locale(token: str) -> str | None:
    """The user's profile language as stored (``es``, ``en``, ``tr``...), or ``None`` when unset or unreadable."""
    locale = _read(token, "/auth/me", "the profile locale", {}).get("locale")
    return locale if isinstance(locale, str) else None


def load_locale(token: str) -> str | None:
    """The user's profile language (``es`` or ``en``), or ``None`` when unset, unsupported or unreadable."""
    locale = load_profile_locale(token)
    return locale if locale in SUPPORTED_LOCALES else None


def load_recent_workouts(token: str, days: int = 7, limit: int = 5) -> list[dict]:
    """Load recent workouts (via backend) for context inclusion in the system prompt."""
    cutoff = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)).isoformat()
    workouts = _read(token, "/workouts", "recent workouts", [], params={"start_date": cutoff})

    result = []
    for w in workouts[:limit]:
        exercises: dict = {}
        for s in w.get("exercise_sets", []):
            ex = s.get("exercise") or {}
            ex_name = ex.get("name", "Unknown")
            label = f"{s.get('value', '')} {s.get('measurement', '')}".strip()
            exercises.setdefault(ex_name, []).append(label)
        start = w.get("start_time", "")
        result.append({
            "date": start[:10] if start else "",
            "title": w.get("title", ""),
            "exercises": exercises,
        })
    return result


def load_consents(token: str) -> frozenset[str]:
    """The purposes the user has granted. Anything unreadable counts as not granted."""
    data = _read(token, "/users/me/consents", "consents", {})
    rows = data.get("consents") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return frozenset()
    return frozenset(
        row["purpose"] for row in rows
        if isinstance(row, dict) and row.get("granted") is True and isinstance(row.get("purpose"), str)
    )
