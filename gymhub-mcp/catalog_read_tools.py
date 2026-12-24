"""Catalog read tools: muscles, exercises, exercise detail and search, media and the user's exercise requests."""

from urllib.parse import quote

import backend_client
from exercise_resolution import label, lang_param, resolve_exercise


# ---------------------------------------------------------------------------
# Exercise catalog
# ---------------------------------------------------------------------------


def _muscle_labels(lang: dict) -> dict | None:
    """``{muscle id: name in the user's language}`` and ``None`` when the backend failed."""
    data = backend_client.get("/muscles", lang or None)
    if backend_client.is_error(data):
        return None
    return {m["id"]: label(m) for m in (data if isinstance(data, list) else []) if m.get("id")}


def list_muscles(args: dict, user_id: str, db) -> dict:
    """Names of the muscle groups available in GymHub, in the user's language (or ``lang``)."""
    lang = lang_param(args.get("lang"))
    if "error" in lang:
        return lang
    data = backend_client.get("/muscles", lang or None)
    if backend_client.is_error(data):
        return data
    return {"muscles": [label(m) for m in (data if isinstance(data, list) else [])]}


def list_exercises(args: dict, user_id: str, db) -> dict:
    """Exercise catalog grouped by muscle, optionally filtered by muscle name (partial match).

    Names come in the user's language (or ``lang``); the muscle filter matches either language.
    """
    lang = lang_param(args.get("lang"))
    if "error" in lang:
        return lang
    muscle_filter = str(args.get("muscle_name") or "").strip().lower()
    data = backend_client.get("/exercises", lang or None)
    if backend_client.is_error(data):
        return data
    muscle_names = _muscle_labels(lang) or {}
    by_muscle: dict = {}
    total = 0
    for ex in (data if isinstance(data, list) else []):
        stored = (ex.get("muscle") or {}).get("name") or ""
        shown = muscle_names.get(ex.get("muscle_id")) or stored or "sin músculo"
        if muscle_filter and muscle_filter not in f"{shown} {stored}".lower():
            continue
        by_muscle.setdefault(shown, []).append(label(ex))
        total += 1
    return {"by_muscle": by_muscle, "total": total}


def get_exercise_detail(args: dict, user_id: str, db) -> dict:
    """One exercise: tracking type, muscles with their role, library info and instructions."""
    lang = lang_param(args.get("lang"))
    if "error" in lang:
        return lang
    found = resolve_exercise(args.get("exercise_name"), lang.get("lang"))
    if "error" in found:
        return found
    exercise_id = found["exercise"]["id"]
    data = backend_client.get(f"/exercises/{quote(str(exercise_id), safe='')}", lang or None)
    if backend_client.is_error(data):
        return data
    return {
        "exercise": label(data),
        "tracking_type": data.get("tracking_type"),
        "muscles": [{"name": label(m), "role": m.get("role")} for m in data.get("muscles") or []],
        "info": {k: v for k, v in (data.get("info") or {}).items() if v},
        "instructions": data.get("instructions") or [],
        "instructions_locale": data.get("instructions_locale"),
    }


MAX_SEARCH_MATCHES = 20


def search_exercises(args: dict, user_id: str, db) -> dict:
    """Search the catalog by name or alias (any language, accents ignored) and/or filter by muscle or equipment.

    Calls ``GET /exercises/search``: every word of the text must match a name or alias of the exercise;
    names come in the user's language (or ``lang``).
    """
    lang = lang_param(args.get("lang"))
    if "error" in lang:
        return lang
    query = str(args.get("query") or "").strip()
    muscle = str(args.get("muscle") or "").strip()
    equipment = str(args.get("equipment") or "").strip()
    if not (query or muscle or equipment):
        return {"error": "query, muscle or equipment is required"}

    params: dict = {"q": query[:200], "limit": MAX_SEARCH_MATCHES, **lang}
    if muscle:
        params["muscle"] = muscle
    if equipment:
        params["equipment"] = equipment[:50]
    data = backend_client.get("/exercises/search", params)
    if backend_client.is_error(data):
        return data

    page = data if isinstance(data, dict) else {}
    matches = []
    for hit in page.get("items") or []:
        item = {"name": label(hit), "muscle": (hit.get("muscle") or {}).get("name"),
                "tracking_type": hit.get("tracking_type")}
        for key in ("equipment", "matched_name"):
            if hit.get(key):
                item[key] = hit[key]
        matches.append({k: v for k, v in item.items() if v is not None})
    total = page.get("total", len(matches))
    result = {"matches": matches, "total_matches": total}
    if total > len(matches):
        result["more_available"] = True
    return result


def get_exercise_media(args: dict, user_id: str, db) -> dict:
    """Tutorial video links and an image for an exercise (exact name, Spanish or English)."""
    name = str(args.get("exercise_name") or "").strip()
    if not name:
        return {"error": "exercise_name is required"}
    found = resolve_exercise(name)
    if "error" in found:
        return found
    exercise_id, resolved = found["exercise"]["id"], found["exercise"]["name"]
    media = backend_client.get(f"/exercises/{quote(str(exercise_id), safe='')}/media")
    if backend_client.is_error(media):
        return media
    videos = [u for u in (media.get("video_url_1"), media.get("video_url_2")) if u]
    return {"exercise": resolved, "videos": videos, "image_url": media.get("image_url")}


def get_my_exercise_requests(args: dict, user_id: str, db) -> dict:
    """Status of the exercises/muscles the user asked the admins to add."""
    data = backend_client.get("/exercise-requests/my")
    if backend_client.is_error(data):
        return data
    requests = []
    for r in (data if isinstance(data, list) else []):
        requests.append({
            "id": r.get("id"),
            "exercise_name": r.get("exercise_name"),
            "muscle": ((r.get("muscle") or {}).get("name")) or r.get("muscle_name"),
            "status": r.get("status"),
            "rejection_reason": r.get("rejection_reason"),
            "created_at": str(r.get("created_at", ""))[:10],
        })
    return {"requests": requests}
