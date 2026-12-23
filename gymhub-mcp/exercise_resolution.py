"""Resolve the exercise name a user typed to one catalog exercise, through the backend.

The backend owns the catalog and its names in every language (``GET /exercises/resolve``).
The tools never match names themselves: they ask, and act only on a single certain match.
"""

import backend_client

MAX_NAME_LEN = 200  # the backend rejects a longer ``text``


def _label(entry: dict) -> str:
    """Name to show the user: the one in their language, else the stored name."""
    return entry.get("display_name") or entry.get("name") or ""


def resolve_exercise(exercise_name) -> dict:
    """Resolve ``exercise_name`` to one exercise.

    Returns ``{"exercise": {"id": ..., "name": ..., "tracking_type": ...}}`` for a certain match. Anything else is
    a dict with ``"error"`` that a tool returns to the model as is, so that it writes
    nothing: a backend error, an ambiguous name (with its ``candidates``) or an unknown one.
    """
    text = str(exercise_name or "").strip()
    if not text:
        return {"error": "exercise_name is required"}
    if len(text) > MAX_NAME_LEN:
        return {"error": f"exercise_name must be at most {MAX_NAME_LEN} characters"}

    data = backend_client.get("/exercises/resolve", {"text": text})
    if backend_client.is_error(data):
        return data

    status = data.get("status") if isinstance(data, dict) else None
    exercise = data.get("exercise") if status == "matched" else None
    if status == "matched" and isinstance(exercise, dict) and exercise.get("id"):
        return {"exercise": {
            "id": exercise["id"], "name": _label(exercise), "tracking_type": exercise.get("tracking_type"),
        }}
    if status == "ambiguous" and data.get("candidates"):
        return {
            "error": (
                f"'{text}' matches several exercises. Nothing was done. "
                "Ask the user which one they mean and call again with its exact name."
            ),
            "status": "ambiguous",
            "candidates": [
                {"name": _label(c), "muscle": (c.get("muscle") or {}).get("name")}
                for c in data["candidates"]
            ],
        }
    if status == "unknown":
        return {
            "error": (
                f"Exercise not found: {text}. Names must be exact (Spanish or English): "
                "use list_exercises to see the catalog."
            ),
            "status": "unknown",
        }
    return {"error": f"Unexpected answer resolving the exercise '{text}'."}
