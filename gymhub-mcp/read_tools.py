"""Read tools — workouts, analytics, health and profile, through the GymHub backend REST API.

The catalog tools are in ``catalog_read_tools`` and the insight tools (correlation, trend, recovery, plan,
overtraining) in ``insight_tools``; both are re-exported here.

Tools no longer touch the database directly; they call the backend via
``backend_client`` (authenticated with the user's JWT from the environment).
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import backend_client
from exercise_resolution import resolve_exercise
from set_fields import SET_FIELDS
from tool_helpers import (
    bounded_days,
    days_cutoff_str,
    done_only,
    duration_min_from_workout,
    group_sets,
    session_status,
)

# The catalog and insight tools live in their own modules; they are re-exported here so that
# ``read_tools`` stays the one place the server and the tests import every read tool from.
from catalog_read_tools import (  # noqa: F401
    get_exercise_detail,
    get_exercise_media,
    get_my_exercise_requests,
    list_exercises,
    list_muscles,
    search_exercises,
)
from insight_tools import (  # noqa: F401
    analyze_performance_correlation,
    generate_workout_plan,
    get_overtraining_risk_assessment,
    predict_performance_trend,
    suggest_recovery_protocol,
)


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def get_workouts(args: dict) -> dict:
    """Return recent workouts with exercise sets and health data (Google Health)."""
    days = int(args.get("days", 30))
    limit = int(args.get("limit", 20))
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    data = backend_client.get("/workouts", {"start_date": cutoff.isoformat()})
    if backend_client.is_error(data):
        return data
    workouts = data if isinstance(data, list) else []
    # The limit counts each status on its own: a week of plans must not push the done sessions out.
    seen = {"done": 0, "planned": 0}
    result = []
    for w in workouts:
        status = session_status(w)
        seen[status] += 1
        if seen[status] > limit:
            continue
        health = w.get("health_data") or {}
        health_dict = None
        if any(health.get(k) for k in ("calories", "heart_rate_avg", "duration_ms", "distance_km")):
            health_dict = {
                "calories": health.get("calories"),
                "heart_rate_avg": health.get("heart_rate_avg"),
                "distance_km": health.get("distance_km"),
                "azm_fat_burn": health.get("azm_fat_burn"),
                "azm_cardio": health.get("azm_cardio"),
                "azm_peak": health.get("azm_peak"),
            }
        start_str = w.get("start_time", "")
        result.append({
            "id": w.get("id"),
            "title": w.get("title"),
            "status": status,
            "date": start_str[:16].replace("T", " ") if start_str else "",
            "duration_min": duration_min_from_workout(w),
            "exercises": group_sets(w),
            "health": health_dict,
        })
    return {"workouts": result, "total": len(result)}


def get_exercise_prs(args: dict) -> dict:
    """Personal records per exercise (optionally a single exercise).

    The backend returns the max lift of the last 60 days per exercise, or the all-time max
    when an exercise has no lift in that window. The endpoint takes no ``days`` parameter.
    """
    exercise_name = args.get("exercise_name")
    exercise_id = None
    if exercise_name:
        found = resolve_exercise(exercise_name)
        if "error" in found:
            return found
        exercise_id = found["exercise"]["id"]
    data = backend_client.get("/analytics/max-lifts")
    if backend_client.is_error(data):
        return data
    items = data if isinstance(data, list) else []
    if exercise_id:
        items = [p for p in items if p.get("exercise_id") == exercise_id]
    return {"prs": items}


def get_analytics_summary(args: dict) -> dict:
    """Return KPI summary (current vs previous period) from the backend."""
    days = int(args.get("days", 30))
    data = backend_client.get("/analytics/summary", {"days": days})
    if backend_client.is_error(data):
        return data
    data["period_days"] = days
    return data


def get_exercise_frequency(args: dict) -> dict:
    """Most-trained exercises in the period (optionally filtered by muscle)."""
    days = int(args.get("days", 90))
    muscle_name = args.get("muscle_name")
    data = backend_client.get("/analytics/frequency", {"days": days})
    if backend_client.is_error(data):
        return data
    items = data if isinstance(data, list) else []
    if muscle_name:
        m = muscle_name.lower()
        items = [e for e in items if m in str(e.get("muscle_name", "")).lower()]
    return {"exercises": items}


def _history_set(row: dict) -> dict:
    """One history row as a set: its set-model fields, or the legacy pair when it has none."""
    fields = {k: row[k] for k in ("set_number", *SET_FIELDS) if row.get(k) is not None}
    if any(k in fields for k in SET_FIELDS):
        return fields
    return {**fields, "value": row.get("value"), "measurement": row.get("measurement")}


def get_exercise_history(args: dict) -> dict:
    """Return all sets for a specific exercise grouped by session date."""
    exercise_name = args.get("exercise_name", "")
    days = int(args.get("days", 90))
    cutoff = days_cutoff_str(days)

    found = resolve_exercise(exercise_name)
    if "error" in found:
        return found
    exercise_id, resolved_name = found["exercise"]["id"], found["exercise"]["name"]

    data = backend_client.get(f"/analytics/exercise-history/{exercise_id}")
    if backend_client.is_error(data):
        return data

    all_rows = data if isinstance(data, list) else []
    rows = [r for r in all_rows if str(r.get("date", ""))[:10] >= cutoff]
    by_date: dict = {}
    for r in sorted(rows, key=lambda r: (r.get("set_number") is None, r.get("set_number") or 0)):
        by_date.setdefault(str(r.get("date", ""))[:10], []).append(_history_set(r))
    history = [{"date": d, "sets": sets_list} for d, sets_list in sorted(by_date.items(), reverse=True)]
    first = all_rows[0] if all_rows else {}
    return {
        "exercise": resolved_name,
        "metric": first.get("metric"),
        "unit": first.get("unit"),
        "history": history,
    }


def get_weight_progress(args: dict) -> dict:
    """Return daily maximum value for a specific exercise over time."""
    exercise_name = args.get("exercise_name", "")
    days = int(args.get("days", 60))

    found = resolve_exercise(exercise_name)
    if "error" in found:
        return found
    exercise_id, resolved_name = found["exercise"]["id"], found["exercise"]["name"]

    data = backend_client.get("/analytics/weight-progress", {"exercise_id": exercise_id, "days": days})
    if backend_client.is_error(data):
        return data

    points = data if isinstance(data, list) else []
    result_data = [{"date": str(p.get("date", ""))[:10], "max_value": p.get("value")} for p in points]
    first = points[0] if points else {}
    return {
        "exercise": resolved_name,
        "metric": first.get("metric"),
        "unit": first.get("unit") or "kg",
        "data": result_data,
    }


def get_daily_health(args: dict) -> dict:
    """Return daily health data (steps, calories, active minutes, etc.)."""
    days = int(args.get("days", 14))
    cutoff = days_cutoff_str(days)
    data = backend_client.get("/health/daily", {"days": days})
    if backend_client.is_error(data):
        return data
    rows = [d for d in data if str(d.get("date", "")) >= cutoff] if isinstance(data, list) else []
    avg_steps = round(sum(d.get("steps") or 0 for d in rows) / len(rows)) if rows else 0
    avg_calories = round(sum(d.get("calories_out") or 0 for d in rows) / len(rows)) if rows else 0
    return {"data": rows, "avg_steps": avg_steps, "avg_calories": avg_calories}


def get_pending_cardio(args: dict) -> dict:
    """List cardio workouts already in GymHub but not yet pushed to Google Calendar.

    These are the activities the user can still upload to their calendar — the
    same list the app's cardio-upload modal shows.
    """
    data = backend_client.get("/workouts/cardio-pending")
    if backend_client.is_error(data):
        return data
    pending = data if isinstance(data, list) else []
    return {"pending": pending, "total": len(pending)}


def get_sleep_logs(args: dict) -> dict:
    """Return sleep logs with duration, efficiency, and stage breakdown."""
    days = int(args.get("days", 14))
    cutoff = days_cutoff_str(days)
    data = backend_client.get("/health/sleep", {"days": days})
    if backend_client.is_error(data):
        return data
    rows = [s for s in data if str(s.get("date", "")) >= cutoff] if isinstance(data, list) else []
    logs = [
        {
            "date": r.get("date"),
            "duration_h": round((r.get("duration_ms") or 0) / 3_600_000, 2),
            "efficiency": r.get("efficiency"),
            "minutes_deep": r.get("minutes_deep"),
            "minutes_rem": r.get("minutes_rem"),
            "minutes_light": r.get("minutes_light"),
            "minutes_awake": r.get("minutes_wake", r.get("minutes_awake")),
        }
        for r in rows
    ]
    avg_duration_h = round(sum(x["duration_h"] for x in logs) / len(logs), 2) if logs else 0.0
    avg_efficiency = round(sum((x["efficiency"] or 0) for x in logs) / len(logs)) if logs else 0
    return {"logs": logs, "avg_duration_h": avg_duration_h, "avg_efficiency": avg_efficiency}


def get_muscle_balance(args: dict) -> dict:
    """Return training volume per muscle group per ISO week (from the backend)."""
    days = int(args.get("days", 90))
    data = backend_client.get("/analytics/muscle-balance", {"days": days})
    if backend_client.is_error(data):
        return data
    balance = data if isinstance(data, list) else []
    totals_by_muscle: dict = {}
    for entry in balance:
        m = entry.get("muscle")
        vol = entry.get("volume") or 0
        totals_by_muscle[m] = round(totals_by_muscle.get(m, 0.0) + vol, 1)
    return {"balance": balance, "totals_by_muscle": totals_by_muscle}


def _period_bounds(start_date: str, end_date: str) -> tuple[str, str] | dict:
    """ISO bounds (end exclusive) of an inclusive YYYY-MM-DD range, or an error envelope."""
    try:
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": "start_date and end_date must be valid dates in YYYY-MM-DD format"}
    if end < start:
        return {"error": "end_date must not be before start_date"}
    return start.isoformat(), (end + timedelta(days=1)).isoformat()


def get_workout_count_in_period(args: dict) -> dict:
    """Count workouts between two dates (inclusive). Dates as YYYY-MM-DD."""
    start_date: str = args.get("start_date", "")
    end_date: str = args.get("end_date", "")
    period = _period_bounds(start_date, end_date)
    if isinstance(period, dict):
        return period
    start_iso, end_iso = period
    data = backend_client.get("/workouts", {"start_date": start_iso, "end_date": end_iso})
    if backend_client.is_error(data):
        return data
    total = len(data) if isinstance(data, list) else 0
    count = len(done_only(data))
    return {"count": count, "planned_count": total - count, "start_date": start_date, "end_date": end_date}


def get_workouts_in_period(args: dict) -> list | dict:
    """Return workouts with full exercise detail between two dates (inclusive)."""
    start_date: str = args.get("start_date", "")
    end_date: str = args.get("end_date", "")
    period = _period_bounds(start_date, end_date)
    if isinstance(period, dict):
        return period
    start_iso, end_iso = period
    data = backend_client.get("/workouts", {"start_date": start_iso, "end_date": end_iso})
    if backend_client.is_error(data):
        return data
    result = []
    for w in (data if isinstance(data, list) else []):
        start_str = w.get("start_time", "")
        result.append({
            "id": w.get("id"),
            "title": w.get("title"),
            "status": session_status(w),
            "date": start_str[:10] if start_str else "",
            "start_time": start_str,
            "end_time": w.get("end_time", ""),
            "duration_min": duration_min_from_workout(w),
            "exercises": group_sets(w),
        })
    return result


def get_user_profile(args: dict) -> dict:
    """Return the user's profile plus their latest weight/body fat."""
    profile = backend_client.get("/auth/me")
    if backend_client.is_error(profile):
        return profile
    logs = backend_client.get("/weight/")
    latest = logs[-1] if isinstance(logs, list) and logs else None
    return {
        "name": profile.get("name"),
        "height_cm": profile.get("height_cm"),
        "locale": profile.get("locale"),
        "health_connected": profile.get("health_connected"),
        "weight_kg": latest.get("weight_kg") if latest else None,
        "body_fat_pct": latest.get("body_fat_pct") if latest else None,
        "weight_date": latest.get("date") if latest else None,
    }


def get_weight_logs(args: dict) -> dict:
    """Return the user's weight and body fat history (from the backend)."""
    days = int(args.get("days", 90))
    cutoff = days_cutoff_str(days)
    data = backend_client.get("/weight/")
    if backend_client.is_error(data):
        return data
    rows = sorted(
        (r for r in data if str(r.get("date", "")) >= cutoff),
        key=lambda r: r.get("date", ""),
    ) if isinstance(data, list) else []
    logs = [
        {"date": r.get("date"), "weight_kg": r.get("weight_kg"), "body_fat_pct": r.get("body_fat_pct")}
        for r in rows
    ]
    return {
        "logs": logs,
        "latest_weight_kg": logs[-1]["weight_kg"] if logs else None,
        "latest_body_fat_pct": logs[-1]["body_fat_pct"] if logs else None,
    }



# ---------------------------------------------------------------------------
# Training analytics (workout frequency, volume trend, session durations)
# ---------------------------------------------------------------------------


def get_workout_frequency(args: dict) -> dict:
    """Workouts per ISO week (zero-filled) plus total and weekly average."""
    days = bounded_days(args, 90)
    data = backend_client.get("/analytics/workout-frequency", {"days": days})
    if backend_client.is_error(data):
        return data
    weeks = [{"week": p.get("week"), "count": p.get("count", 0)}
             for p in (data if isinstance(data, list) else [])]
    total = sum(w["count"] for w in weeks)
    avg = round(total / len(weeks), 1) if weeks else 0.0
    return {"weeks": weeks, "total_workouts": total, "avg_per_week": avg, "period_days": days}


def get_volume_trend(args: dict) -> dict:
    """Total training volume (kg) per session, chronologically, with totals."""
    days = bounded_days(args, 90)
    data = backend_client.get("/analytics/volume-trend", {"days": days})
    if backend_client.is_error(data):
        return data
    sessions = [{"date": str(p.get("date", ""))[:10], "volume": p.get("volume", 0.0),
                 "volume_kind": p.get("volume_kind")}
                for p in (data if isinstance(data, list) else [])]
    peak = max(sessions, key=lambda s: s["volume"]) if sessions else None
    return {
        "sessions": sessions,
        "volume_kind_note": (
            "volume_kind 'load' = sum of reps x weight; 'legacy' = the historical estimate for sessions "
            "recorded without reps (not comparable with 'load')."
        ),
        "total_volume": round(sum(s["volume"] for s in sessions), 1),
        "max_session": peak,
        "unit": "kg",
        "period_days": days,
    }


def get_session_durations(args: dict) -> dict:
    """Duration in minutes of each session, with average, min and max."""
    days = bounded_days(args, 90)
    data = backend_client.get("/analytics/session-durations", {"days": days})
    if backend_client.is_error(data):
        return data
    sessions = [{"date": str(p.get("date", ""))[:10], "duration_min": p.get("duration_min", 0.0)}
                for p in (data if isinstance(data, list) else [])]
    mins = [s["duration_min"] for s in sessions]
    return {
        "sessions": sessions,
        "avg_min": round(sum(mins) / len(mins), 1) if mins else None,
        "min_min": min(mins) if mins else None,
        "max_min": max(mins) if mins else None,
        "period_days": days,
    }


def get_workout_detail(args: dict) -> dict:
    """Full detail of one workout by id (ids come from get_workouts)."""
    workout_id = str(args.get("workout_id") or "").strip()
    if not workout_id:
        return {"error": "workout_id is required"}
    w = backend_client.get(f"/workouts/{quote(workout_id, safe='')}")
    if backend_client.is_error(w):
        return w
    health = w.get("health_data") or {}
    health_dict = None
    if any(health.get(k) for k in ("calories", "heart_rate_avg", "duration_ms", "distance_km")):
        health_dict = {k: health.get(k) for k in
                       ("calories", "heart_rate_avg", "distance_km", "azm_fat_burn", "azm_cardio", "azm_peak")}
    start = w.get("start_time", "")
    return {
        "id": w.get("id"),
        "title": w.get("title"),
        "status": session_status(w),
        "date": start[:16].replace("T", " ") if start else "",
        "duration_min": duration_min_from_workout(w),
        "exercises": group_sets(w),
        "health": health_dict,
    }
