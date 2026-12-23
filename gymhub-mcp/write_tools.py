"""Write tools — call the GymHub backend API via backend_client."""

import os

import httpx

import backend_client


def _resolve_exercise_id(exercise_name: str) -> str | None:
    """Look up an exercise by partial name match via the backend REST API."""
    data = backend_client.get("/exercises")
    if backend_client.is_error(data) or not isinstance(data, list):
        return None
    n = exercise_name.lower()
    for ex in data:
        if n in ex.get("name", "").lower():
            return ex.get("id")
    return None


def create_workout(args: dict, token: str) -> dict:
    """Create a new workout with exercises and sets via the backend API."""
    title: str = args.get("title", "Workout")
    start_time: str = args.get("start_time", "")
    end_time: str = args.get("end_time", "")
    exercises: list = args.get("exercises", [])

    exercise_sets = []
    for ex_entry in exercises:
        ex_name = ex_entry.get("exercise_name", "")
        ex_id = _resolve_exercise_id(ex_name)
        if not ex_id:
            return {"error": f"Exercise not found: {ex_name}"}
        for s in ex_entry.get("sets", []):
            exercise_sets.append({
                "exercise_id": ex_id,
                "value": s.get("value", ""),
                "measurement": s.get("measurement", "kg"),
                "is_completed": True,
            })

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
    value: str = args.get("value", "")
    measurement: str = args.get("measurement", "kg")

    workout = backend_client.get(f"/workouts/{workout_id}")
    if backend_client.is_error(workout):
        return {"error": f"Workout not found: {workout_id}"}

    existing_sets = [
        {
            "exercise_id": s["exercise_id"],
            "value": s["value"],
            "measurement": s["measurement"],
            "is_completed": s.get("is_completed", True),
        }
        for s in workout.get("exercise_sets", [])
    ]

    ex_id = _resolve_exercise_id(exercise_name)
    if not ex_id:
        return {"error": f"Exercise not found: {exercise_name}"}

    exercises_data = backend_client.get("/exercises")
    resolved_name = exercise_name
    if isinstance(exercises_data, list):
        for ex in exercises_data:
            if ex.get("id") == ex_id:
                resolved_name = ex.get("name", exercise_name)
                break

    new_set = {"exercise_id": ex_id, "value": value, "measurement": measurement, "is_completed": True}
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
        "set_added": f"{value} {measurement}".strip(),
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


def _ai_url() -> str:
    """AI server base URL: AI_URL, else the deprecated AI_SERVER_URL, else the dev default."""
    return os.environ.get("AI_URL") or os.environ.get("AI_SERVER_URL") or "http://localhost:8001"


def save_memory(args: dict, token: str) -> dict:
    """Save a memory fact for the current user via the ai-server."""
    ai_url = _ai_url()
    try:
        r = httpx.post(
            f"{ai_url}/chat/memory",
            json={"key": args["key"], "value": args["value"]},
            headers={"Authorization": f"Bearer {token}"},
            timeout=10.0,
        )
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        return {"error": str(exc)}


def get_memories(args: dict, token: str) -> dict:
    """Retrieve all stored memory facts for the current user."""
    ai_url = _ai_url()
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

    exercises = backend_client.get("/exercises")
    if isinstance(exercises, list):
        for ex in exercises:
            if ex.get("name", "").strip().lower() == exercise_name.lower():
                return {"ok": False, "error": f"The exercise already exists: {ex.get('name')}"}

    muscles = backend_client.get("/muscles")
    muscle = None
    if isinstance(muscles, list):
        muscle = next((m for m in muscles if m.get("name", "").lower() == muscle_name.lower()), None)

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
        "muscle": muscle["name"] if muscle else muscle_name,
    }
