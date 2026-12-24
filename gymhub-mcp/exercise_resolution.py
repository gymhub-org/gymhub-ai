"""Resolve the exercise name a user typed to one catalog exercise, through the backend.

The backend owns the catalog and its names in every language (``GET /exercises/resolve``).
The tools never match names themselves: they ask, and act only on a single certain match.
"""

import backend_client

MAX_NAME_LEN = 200  # the backend rejects a longer ``text``


def label(entry: dict) -> str:
    """Name to show the user: the one in their language, else the stored name."""
    return entry.get("display_name") or entry.get("name") or ""


SUPPORTED_LANGS = ("es", "en")


def lang_param(value) -> dict:
    """Query params for the ``lang`` a tool was asked to answer in.

    Empty when ``lang`` is not given: the backend then uses the user's locale. A value that is not
    ``es`` or ``en`` is an error (``{"error": ...}``), so the tool never calls the backend with it.
    """
    lang = str(value or "").strip().lower()
    if not lang:
        return {}
    if lang not in SUPPORTED_LANGS:
        return {"error": f"lang must be one of: {', '.join(SUPPORTED_LANGS)}"}
    return {"lang": lang}


def resolve_exercise(exercise_name, lang: str | None = None) -> dict:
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

    data = backend_client.get("/exercises/resolve", {"text": text, **({"lang": lang} if lang else {})})
    if backend_client.is_error(data):
        return data

    status = data.get("status") if isinstance(data, dict) else None
    exercise = data.get("exercise") if status == "matched" else None
    if status == "matched" and isinstance(exercise, dict) and exercise.get("id"):
        return {"exercise": {
            "id": exercise["id"], "name": label(exercise), "tracking_type": exercise.get("tracking_type"),
        }}
    if status == "ambiguous" and data.get("candidates"):
        return {
            "error": (
                f"'{text}' matches several exercises. Nothing was done. "
                "Ask the user which one they mean and call again with its exact name."
            ),
            "status": "ambiguous",
            "candidates": [
                {"name": label(c), "muscle": (c.get("muscle") or {}).get("name")}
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
