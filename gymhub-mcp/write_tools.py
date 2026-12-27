"""Write tools — call the GymHub backend API via backend_client."""


import httpx

import backend_client
import settings
from exercise_resolution import resolve_exercise
from set_fields import build_set, check_for_type, describe_set, resend_stored_set


def create_workout(args: dict, token: str) -> dict:
    """Create a new workout with exercises and sets via the backend API."""
    title: str = args.get("title", "Workout")
    start_time: str = args.get("start_time", "")
    end_time: str = args.get("end_time", "")
    exercises: list = args.get("exercises") or []

    exercise_sets = []
    for ex_entry in exercises:
        ex_name = ex_entry.get("exercise_name", "")
        found = resolve_exercise(ex_name)
        if "error" in found:
            return found
        ex_id, kind = found["exercise"]["id"], found["exercise"]["tracking_type"]
        for number, s in enumerate(ex_entry.get("sets", []), start=1):
            fields = build_set(s)
            if "error" in fields:
                return {"error": f"{ex_name}, set {number}: {fields['error']}"}
            misfit = check_for_type(kind, fields)
            if misfit:
                return {"error": f"{ex_name}, set {number}: {misfit} Nothing was written."}
            exercise_sets.append({"exercise_id": ex_id, **fields, "is_completed": True})

    data = backend_client.post("/workouts", json={
        "title": title,
        "start_time": start_time,
        "end_time": end_time,
        "exercise_sets": exercise_sets,
    })
    if backend_client.is_error(data):
        return data
    return {
        "success": True,
        "workout_id": data.get("id"),
        "title": data.get("title"),
        "sets_created": len(exercise_sets),
    }


def add_set_to_workout(args: dict, token: str) -> dict:
    """Append a single set to an existing workout without losing existing sets."""
    workout_id: str = args.get("workout_id", "")
    exercise_name: str = args.get("exercise_name", "")
    new_fields = build_set({
        "reps": args.get("reps"),
        "weight_kg": args.get("weight_kg"),
        "duration_s": args.get("duration_s"),
        "distance_m": args.get("distance_m"),
        "value": args.get("value"),
        "measurement": args.get("measurement"),
    })
    if "error" in new_fields:
        return {"error": f"{exercise_name}: {new_fields['error']}"}

    workout = backend_client.get(f"/workouts/{workout_id}")
    if backend_client.is_error(workout):
        return {"error": f"Workout not found: {workout_id}"}

    existing_sets = [resend_stored_set(s) for s in workout.get("exercise_sets", [])]

    found = resolve_exercise(exercise_name)
    if "error" in found:
        return found
    ex_id, resolved_name = found["exercise"]["id"], found["exercise"]["name"]
    misfit = check_for_type(found["exercise"]["tracking_type"], new_fields)
    if misfit:
        return {"error": f"{resolved_name}: {misfit} Nothing was written."}

    new_set = {"exercise_id": ex_id, **new_fields, "is_completed": True}
    updated_sets = existing_sets + [new_set]

    data = backend_client.put(f"/workouts/{workout_id}", json={
        "title": workout.get("title", ""),
        "start_time": workout.get("start_time", ""),
        "end_time": workout.get("end_time", ""),
        "exercise_sets": updated_sets,
    })
    if backend_client.is_error(data):
        return data
    return {
        "success": True,
        "exercise": resolved_name,
        "set_added": describe_set(new_fields),
        "total_sets": len(updated_sets),
    }


def sync_pending_cardio(args: dict, token: str) -> dict:
    """Push the user's pending cardio workouts to Google Calendar.

    Reads the same pending list the app shows (cardio workouts not yet on the
    calendar) and uploads all of them in one call.
    """
    pending = backend_client.get("/workouts/cardio-pending")
    if backend_client.is_error(pending):
        return pending
    workout_ids = [w["id"] for w in pending if isinstance(w, dict) and w.get("id")]
    if not workout_ids:
        return {
            "success": True,
            "synced": 0,
            "message": "No hay cardios pendientes de subir al calendario.",
        }
    data = backend_client.post(
        "/workouts/sync-cardio-to-calendar", json={"workout_ids": workout_ids}
    )
    if backend_client.is_error(data):
        return data
    synced = data.get("synced", 0)
    return {
        "success": True,
        "synced": synced,
        "already_synced": data.get("already_synced", 0),
        "failed": data.get("failed", 0),
        "message": f"{synced} cardio(s) subido(s) al calendario de Google.",
    }


def sync_health_to_workout(args: dict, token: str) -> dict:
    """Associate Google Health activity data (calories, HR, AZM zones) with a specific workout."""
    workout_id: str = args.get("workout_id", "")
    data = backend_client.post(f"/workouts/{workout_id}/sync-health")
    if backend_client.is_error(data):
        return data
    # The endpoint returns the health record itself (flat), not a workout wrapping it.
    health = data
    duration_min = round(health["duration_ms"] / 60000, 1) if (health.get("duration_ms") or 0) > 0 else None
    return {
        "success": True,
        "calories": health.get("calories"),
        "heart_rate_avg": health.get("heart_rate_avg"),
        "duration_min": duration_min,
    }


# The limits of the backend, checked here so the user is never offered a memory that cannot be stored.
MAX_MEMORY_KEY_LEN = 100
MAX_MEMORY_VALUE_LEN = 500


def save_memory(args: dict, token: str) -> dict:
    """Propose a memory fact. Nothing is stored: only the user can do that, from the app.

    A memory can be health data (an injury), so the model cannot save one on its own.
    """
    key = str(args.get("key") or "").strip()
    value = str(args.get("value") or "").strip()
    if not key or not value:
        return {"error": "key and value are required"}
    if len(key) > MAX_MEMORY_KEY_LEN or len(value) > MAX_MEMORY_VALUE_LEN:
        return {"error": f"key is limited to {MAX_MEMORY_KEY_LEN} characters and value to {MAX_MEMORY_VALUE_LEN}"}
    return {
        "pending_confirmation": True,
        "saved": False,
        "memory": {"key": key, "value": value},
        "message": "Not saved. The app asks the user to confirm and only their answer there stores it.",
    }


def get_memories(args: dict, token: str) -> dict:
    """Retrieve all stored memory facts for the current user."""
    ai_url = settings.ai_url()
    try:
        r = httpx.get(
            f"{ai_url}/chat/memory",
            headers={"Authorization": f"Bearer {token}"},
            timeout=10.0,
        )
        r.raise_for_status()
        return {"memories": r.json()}
    except Exception as exc:
        return {"error": str(exc)}


def log_weight(args: dict, token: str) -> dict:
    """Log or update the user's weight and optional body fat % for a date (upserts by date)."""
    try:
        payload: dict = {"date": args["date"], "weight_kg": float(args["weight_kg"])}
        if args.get("body_fat_pct") is not None:
            payload["body_fat_pct"] = float(args["body_fat_pct"])
    except (KeyError, TypeError, ValueError):
        return {"error": "date and a numeric weight_kg are required (body_fat_pct must be numeric too)"}
    data = backend_client.post("/weight/", json=payload)
    if backend_client.is_error(data):
        return data
    return {"ok": True, "date": payload["date"], "weight_kg": payload["weight_kg"]}


def delete_weight_log(args: dict, token: str) -> dict:
    """Delete the weight log entry for a specific date."""
    date: str = args["date"]
    entries = backend_client.get("/weight/", params={"date": date})
    if backend_client.is_error(entries) or not isinstance(entries, list) or not entries:
        return {"ok": False, "error": f"No weight entry found for {date}"}
    entry_id = entries[0]["id"]
    data = backend_client.delete(f"/weight/{entry_id}")
    if backend_client.is_error(data):
        return data
    return {"ok": True, "deleted_date": date}


MAX_REQUEST_NAME_LEN = 100


def request_exercise(args: dict, token: str) -> dict:
    """Ask the admins to add an exercise to the catalog (creates a pending request).

    If the muscle already exists the request is of type ``exercise``; otherwise it
    is ``muscle_with_exercise`` so the admins can create the muscle too. Refuses
    when the exercise already exists, to avoid duplicate requests.
    """
    exercise_name = str(args.get("exercise_name") or "").strip()
    muscle_name = str(args.get("muscle_name") or "").strip()
    if not exercise_name or not muscle_name:
        return {"ok": False, "error": "exercise_name and muscle_name are required"}
    if len(exercise_name) > MAX_REQUEST_NAME_LEN or len(muscle_name) > MAX_REQUEST_NAME_LEN:
        return {"ok": False, "error": f"names must be at most {MAX_REQUEST_NAME_LEN} characters"}

    found = resolve_exercise(exercise_name)
    if "exercise" in found:
        return {"ok": False, "error": f"The exercise already exists: {found['exercise']['name']}"}
    if found.get("status") != "unknown":
        return {"ok": False, **found}  # ambiguous or backend error: no request on a doubt

    muscles = backend_client.get("/muscles")
    muscle = None
    if isinstance(muscles, list):
        wanted = muscle_name.lower()
        muscle = next((m for m in muscles
                       if wanted in (str(m.get("name", "")).lower(), str(m.get("display_name") or "").lower(),
                                     str(m.get("slug") or "").lower())), None)

    if muscle:
        payload = {"type": "exercise", "exercise_name": exercise_name, "muscle_id": muscle["id"]}
    else:
        payload = {"type": "muscle_with_exercise", "exercise_name": exercise_name, "muscle_name": muscle_name}

    data = backend_client.post("/exercise-requests", json=payload)
    if backend_client.is_error(data):
        return data
    return {
        "ok": True,
        "request_id": data.get("id"),
        "status": data.get("status"),
        "exercise_name": exercise_name,
        "muscle": (muscle.get("display_name") or muscle["name"]) if muscle else muscle_name,
    }
