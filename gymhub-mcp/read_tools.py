"""Read tools — fetch the user's data through the GymHub backend REST API.

Tools no longer touch the database directly; they call the backend via
``backend_client`` (authenticated with the user's JWT from the environment).
The ``user_id``/``db`` parameters are kept in the signatures for backward
compatibility with the server wrappers but are ignored.
"""

import re
import unicodedata
import statistics
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import backend_client
from exercise_resolution import label, lang_param, resolve_exercise
from set_fields import SET_FIELDS


def _days_cutoff_str(days: int) -> str:
    """YYYY-MM-DD cutoff `days` days ago (UTC, naive)."""
    return (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)).strftime("%Y-%m-%d")


MAX_DAYS = 3650


def _bounded_days(args: dict, default: int) -> int:
    """Read ``days`` from tool args and clamp it to [1, MAX_DAYS]."""
    try:
        days = int(args.get("days", default))
    except (TypeError, ValueError):
        days = default
    return max(1, min(days, MAX_DAYS))


def _parse_exercise_value(value_str: str) -> float:
    """Return the numeric weight stored in an ExerciseSet value.

    Normalises Spanish decimal comma. Non-numeric values yield 0.0.
    """
    m = re.match(r"\s*(\d+\.?\d*)", value_str.replace(",", "."))
    return float(m.group(1)) if m else 0.0


def _duration_min_from_workout(w: dict):
    """Compute duration in minutes from a REST workout dict."""
    health = w.get("health_data") or {}
    dur_ms = health.get("duration_ms") or 0
    if dur_ms > 0:
        return round(dur_ms / 60_000, 1)
    start = w.get("start_time", "")
    end = w.get("end_time", "")
    if start and end and end > start:
        try:
            s = datetime.fromisoformat(start.rstrip("Z"))
            e = datetime.fromisoformat(end.rstrip("Z"))
            return round((e - s).total_seconds() / 60, 1)
        except Exception:
            pass
    return None


def _group_sets(w: dict) -> dict:
    """Group exercise sets by exercise name into {name: ['80 kg', ...]}."""
    exercises: dict = {}
    for s in w.get("exercise_sets", []):
        ex = s.get("exercise") or {}
        name = ex.get("name", "Unknown")
        label = f"{s.get('value', '')} {s.get('measurement', '')}".strip()
        exercises.setdefault(name, []).append(label)
    return exercises


def _volume_from_workouts(workouts_list: list) -> float:
    """Sum parsed weight values across all sets in a list of REST workout dicts."""
    total = 0.0
    for w in workouts_list:
        for s in w.get("exercise_sets", []):
            total += _parse_exercise_value(s.get("value", ""))
    return total


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def get_workouts(args: dict, user_id: str, db) -> dict:
    """Return recent workouts with exercise sets and health data (Google Health)."""
    days = int(args.get("days", 30))
    limit = int(args.get("limit", 20))
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
    data = backend_client.get("/workouts", {"start_date": cutoff.isoformat()})
    if backend_client.is_error(data):
        return data
    workouts = data if isinstance(data, list) else []
    result = []
    for w in workouts[:limit]:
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
            "date": start_str[:16].replace("T", " ") if start_str else "",
            "duration_min": _duration_min_from_workout(w),
            "exercises": _group_sets(w),
            "health": health_dict,
        })
    return {"workouts": result, "total": len(result)}


def get_exercise_prs(args: dict, user_id: str, db) -> dict:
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


def get_analytics_summary(args: dict, user_id: str, db) -> dict:
    """Return KPI summary (current vs previous period) from the backend."""
    days = int(args.get("days", 30))
    data = backend_client.get("/analytics/summary", {"days": days})
    if backend_client.is_error(data):
        return data
    data["period_days"] = days
    return data


def get_exercise_frequency(args: dict, user_id: str, db) -> dict:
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


def get_exercise_history(args: dict, user_id: str, db) -> dict:
    """Return all sets for a specific exercise grouped by session date."""
    exercise_name = args.get("exercise_name", "")
    days = int(args.get("days", 90))
    cutoff = _days_cutoff_str(days)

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


def get_weight_progress(args: dict, user_id: str, db) -> dict:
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


def get_daily_health(args: dict, user_id: str, db) -> dict:
    """Return daily health data (steps, calories, active minutes, etc.)."""
    days = int(args.get("days", 14))
    cutoff = _days_cutoff_str(days)
    data = backend_client.get("/health/daily", {"days": days})
    if backend_client.is_error(data):
        return data
    rows = [d for d in data if str(d.get("date", "")) >= cutoff] if isinstance(data, list) else []
    avg_steps = round(sum(d.get("steps") or 0 for d in rows) / len(rows)) if rows else 0
    avg_calories = round(sum(d.get("calories_out") or 0 for d in rows) / len(rows)) if rows else 0
    return {"data": rows, "avg_steps": avg_steps, "avg_calories": avg_calories}


def get_pending_cardio(args: dict, user_id: str, db) -> dict:
    """List cardio workouts already in GymHub but not yet pushed to Google Calendar.

    These are the activities the user can still upload to their calendar — the
    same list the app's cardio-upload modal shows.
    """
    data = backend_client.get("/workouts/cardio-pending")
    if backend_client.is_error(data):
        return data
    pending = data if isinstance(data, list) else []
    return {"pending": pending, "total": len(pending)}


def get_sleep_logs(args: dict, user_id: str, db) -> dict:
    """Return sleep logs with duration, efficiency, and stage breakdown."""
    days = int(args.get("days", 14))
    cutoff = _days_cutoff_str(days)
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


def get_muscle_balance(args: dict, user_id: str, db) -> dict:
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


def get_workout_count_in_period(args: dict, user_id: str, db) -> dict:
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
    count = len(data) if isinstance(data, list) else 0
    return {"count": count, "start_date": start_date, "end_date": end_date}


def get_workouts_in_period(args: dict, user_id: str, db) -> list:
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
            "date": start_str[:10] if start_str else "",
            "start_time": start_str,
            "end_time": w.get("end_time", ""),
            "duration_min": _duration_min_from_workout(w),
            "exercises": _group_sets(w),
        })
    return result


def get_user_profile(args: dict, user_id: str, db) -> dict:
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


def get_weight_logs(args: dict, user_id: str, db) -> dict:
    """Return the user's weight and body fat history (from the backend)."""
    days = int(args.get("days", 90))
    cutoff = _days_cutoff_str(days)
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
# Advanced analysis tools (compute via REST data)
# ---------------------------------------------------------------------------


def analyze_performance_correlation(args: dict, user_id: str, db) -> dict:
    """Pearson correlation between two health/performance metrics."""
    metric1: str = args.get("metric1", "")
    metric2: str = args.get("metric2", "")
    days: int = int(args.get("days", 60))
    cutoff = _days_cutoff_str(days)

    def _get_series(metric: str) -> dict:
        series: dict = {}
        if metric in ("sleep_duration", "sleep_efficiency"):
            data = backend_client.get("/health/sleep", {"days": days})
            if backend_client.is_error(data) or not isinstance(data, list):
                return series
            for r in data:
                date = str(r.get("date", ""))[:10]
                if date < cutoff:
                    continue
                if metric == "sleep_duration":
                    ms = r.get("duration_ms") or 0
                    if ms > 0:
                        series[date] = ms / 3_600_000
                else:
                    eff = r.get("efficiency")
                    if eff is not None:
                        series[date] = float(eff)
        elif metric in ("resting_hr", "steps"):
            data = backend_client.get("/health/daily", {"days": days})
            if backend_client.is_error(data) or not isinstance(data, list):
                return series
            field = "resting_heart_rate" if metric == "resting_hr" else "steps"
            for r in data:
                date = str(r.get("date", ""))[:10]
                if date < cutoff:
                    continue
                val = r.get(field) or 0
                if val > 0:
                    series[date] = float(val)
        elif metric == "workout_volume":
            cutoff_dt = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)
            data = backend_client.get("/workouts", {"start_date": cutoff_dt.isoformat()})
            if backend_client.is_error(data) or not isinstance(data, list):
                return series
            for w in data:
                date = str(w.get("start_time", ""))[:10]
                if not date or date < cutoff:
                    continue
                vol = _volume_from_workouts([w])
                if vol > 0:
                    series[date] = series.get(date, 0.0) + vol
        elif metric == "weight":
            data = backend_client.get("/weight/")
            if backend_client.is_error(data) or not isinstance(data, list):
                return series
            for r in data:
                date = str(r.get("date", ""))[:10]
                if date < cutoff:
                    continue
                val = r.get("weight_kg")
                if val:
                    series[date] = float(val)
        return series

    s1 = _get_series(metric1)
    s2 = _get_series(metric2)

    common_dates = sorted(set(s1.keys()) & set(s2.keys()))
    if len(common_dates) < 3:
        return {
            "metric1": metric1,
            "metric2": metric2,
            "correlation_r": None,
            "sample_size": len(common_dates),
            "interpretation": "Datos insuficientes para calcular correlación (mín. 3 puntos).",
        }

    v1 = [s1[d] for d in common_dates]
    v2 = [s2[d] for d in common_dates]

    try:
        r = statistics.correlation(v1, v2)
    except statistics.StatisticsError:
        r = None

    abs_r = abs(r) if r is not None else 0
    if r is None:
        interpretation = "No se pudo calcular la correlación."
    elif abs_r >= 0.7:
        direction = "positiva" if r > 0 else "negativa"
        interpretation = f"Correlación {direction} fuerte ({r:.3f})"
    elif abs_r >= 0.4:
        direction = "positiva" if r > 0 else "negativa"
        interpretation = f"Correlación {direction} moderada ({r:.3f})"
    else:
        direction = "positiva" if r > 0 else "negativa"
        interpretation = f"Correlación {direction} débil ({r:.3f})"

    return {
        "metric1": metric1,
        "metric2": metric2,
        "correlation_r": round(r, 4) if r is not None else None,
        "sample_size": len(common_dates),
        "interpretation": interpretation,
    }


def predict_performance_trend(args: dict, user_id: str, db) -> dict:
    """Simple OLS linear regression to predict exercise performance trend."""
    exercise_name: str = args.get("exercise_name", "")
    days: int = int(args.get("days", 30))

    found = resolve_exercise(exercise_name)
    if "error" in found:
        return found
    exercise_id, resolved_name = found["exercise"]["id"], found["exercise"]["name"]

    data = backend_client.get("/analytics/weight-progress", {"exercise_id": exercise_id, "days": days})
    if backend_client.is_error(data):
        return data

    daily_max: dict = {}
    for p in (data if isinstance(data, list) else []):
        date_key = str(p.get("date", ""))[:10]
        val = float(p.get("value") or 0)
        if val > 0:
            daily_max[date_key] = max(daily_max.get(date_key, 0.0), val)

    if len(daily_max) < 2:
        return {
            "exercise": resolved_name,
            "data_points": len(daily_max),
            "slope_per_week": None,
            "current_max": max(daily_max.values()) if daily_max else None,
            "projected_max_in_days": None,
            "trend": "insufficient_data",
        }

    sorted_dates = sorted(daily_max.keys())
    values = [daily_max[d] for d in sorted_dates]
    n = len(values)
    x_mean = (n - 1) / 2.0
    y_mean = sum(values) / n

    num = sum((i - x_mean) * (v - y_mean) for i, v in enumerate(values))
    den = sum((i - x_mean) ** 2 for i in range(n))

    slope = num / den if den != 0 else 0.0
    slope_per_week = slope * 7
    current_max = values[-1]
    projected = current_max + slope * 30

    if abs(slope_per_week) < 0.01:
        trend = "estable"
    elif slope_per_week > 0:
        trend = "mejorando"
    else:
        trend = "bajando"

    return {
        "exercise": resolved_name,
        "data_points": n,
        "slope_per_week": round(slope_per_week, 4),
        "current_max": current_max,
        "projected_max_in_days": round(projected, 2),
        "trend": trend,
    }


# Recovery focus picked from the user's own words (Spanish or English). First match wins,
# so the most serious one is listed first.
_RECOVERY_FOCUS = (
    ("injury", ("lesi", "injur", "tendin", "esguince", "dolor articular", "me duele")),
    ("sleep", ("sueño", "dormir", "duermo", "insomnio", "sleep")),
    ("soreness", ("agujetas", "dolor muscular", "soreness", "doms", "sore")),
    ("fatigue", ("fatig", "cansa", "agotad", "tired", "exhaust")),
)

_RECOVERY_ADVICE = {
    "injury": [
        "Para el ejercicio o la zona que duele y no entrenes con dolor.",
        "Si el dolor persiste más de unos días, consulta a un fisioterapeuta o médico.",
    ],
    "sleep": [
        "Apunta a 7-9 horas de sueño con horarios regulares.",
        "Evita entrenar intenso en las 3 horas previas a dormir.",
    ],
    "soreness": [
        "Haz movilidad y cardio suave; las agujetas no impiden entrenar otros grupos musculares.",
        "Espera 48-72 horas antes de volver a cargar fuerte el músculo dolorido.",
    ],
    "fatigue": [
        "Reduce el volumen un 20-30% esta semana (una semana de descarga).",
        "Prioriza el sueño y la ingesta de proteínas y carbohidratos.",
    ],
    "general": [
        "Alterna días de carga alta con días suaves y respeta al menos un día de descanso por semana.",
    ],
}


def _recovery_focus(reason) -> str:
    text = str(reason or "").strip().lower()
    for focus, words in _RECOVERY_FOCUS:
        if any(w in text for w in words):
            return focus
    return "general"


def suggest_recovery_protocol(args: dict, user_id: str, db) -> dict:
    """Evaluate recovery signals (last 3 workouts, sleep, resting HR) and pick advice from ``reason``.

    ``reason`` is what the user says is wrong (injury, sleep, soreness, fatigue); an empty or
    unrecognised reason gives the general advice.
    """
    reason = str(args.get("reason") or "").strip()
    focus = _recovery_focus(reason)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff_14d = (now - timedelta(days=14)).isoformat()

    workouts_data = backend_client.get("/workouts", {"start_date": cutoff_14d})
    # The backend lists workouts newest first, but sort anyway so the three most
    # recent ones are used whatever the response order is.
    workouts = sorted(
        workouts_data if isinstance(workouts_data, list) else [],
        key=lambda w: str(w.get("start_time", "")),
        reverse=True,
    )[:3]

    total_volume = _volume_from_workouts(workouts)
    total_duration = 0.0
    for w in workouts:
        total_duration += (_duration_min_from_workout(w) or 0)

    sleep_data = backend_client.get("/health/sleep", {"days": 7})
    sleep_rows = [
        s for s in (sleep_data if isinstance(sleep_data, list) else [])
        if s.get("efficiency") is not None
    ]
    avg_sleep_efficiency = (
        round(sum(r["efficiency"] for r in sleep_rows) / len(sleep_rows)) if sleep_rows else None
    )
    avg_sleep_duration_h = (
        round(sum((r.get("duration_ms") or 0) for r in sleep_rows) / len(sleep_rows) / 3_600_000, 2)
        if sleep_rows else None
    )

    health_data = backend_client.get("/health/daily", {"days": 7})
    health_rows = [
        r for r in (health_data if isinstance(health_data, list) else [])
        if (r.get("resting_heart_rate") or 0) > 0
    ]
    avg_resting_hr = (
        round(sum(r["resting_heart_rate"] for r in health_rows) / len(health_rows)) if health_rows else None
    )

    sleep_deficit = avg_sleep_duration_h is not None and avg_sleep_duration_h < 7.0

    advice = list(_RECOVERY_ADVICE[focus])
    if sleep_deficit and focus != "sleep":
        advice.append("Duermes menos de 7 h de media: mejorar el sueño acelerará tu recuperación.")

    return {
        "reason": reason,
        "focus": focus,
        "advice": advice,
        "total_load_kg": round(total_volume, 1),
        "total_duration_min": round(total_duration, 1),
        "workout_count": len(workouts),
        "avg_sleep_efficiency": avg_sleep_efficiency,
        "avg_sleep_duration_h": avg_sleep_duration_h,
        "sleep_deficit": sleep_deficit,
        "avg_resting_hr": avg_resting_hr,
    }


MIN_PLAN_WEEKS, MAX_PLAN_WEEKS, DEFAULT_PLAN_WEEKS = 1, 52, 4


def _plan_weeks(value) -> int | None:
    """``duration_weeks`` as an int in [1, 52], or None when it is missing, fractional or out of range."""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not number.is_integer() or not MIN_PLAN_WEEKS <= number <= MAX_PLAN_WEEKS:
        return None
    return int(number)


def generate_workout_plan(args: dict, user_id: str, db) -> dict:
    """Gather data for LLM to build a personalized workout plan of ``duration_weeks`` (1-52, default 4)."""
    weeks = _plan_weeks(args.get("duration_weeks", DEFAULT_PLAN_WEEKS))
    if weeks is None:
        return {"error": f"duration_weeks must be a whole number of weeks between "
                         f"{MIN_PLAN_WEEKS} and {MAX_PLAN_WEEKS}"}
    focus_groups: list = args.get("focus_muscle_groups", [])
    goal: str = args.get("goal", "")
    intensity_level: str = args.get("intensity_level", "moderate")

    exercises_data = backend_client.get("/exercises")
    exercises_list = exercises_data if isinstance(exercises_data, list) else []

    exercises_by_muscle: dict = {}
    for focus in focus_groups:
        f = focus.lower()
        exercises_by_muscle[focus] = [
            label(ex) for ex in exercises_list
            if f in (ex.get("muscle") or {}).get("name", "").lower()
        ]

    prs_data = backend_client.get("/analytics/max-lifts")
    prs_list = prs_data if isinstance(prs_data, list) else []

    prs = []
    for focus in focus_groups:
        f = focus.lower()
        pr_map: dict = {}
        for pr in prs_list:
            muscle_name = (pr.get("muscle_name") or "").lower()
            if f in muscle_name:
                ex_name = pr.get("exercise_name") or pr.get("exercise", "")
                val = pr.get("max_value") or 0
                if val > 0 and (ex_name not in pr_map or val > pr_map[ex_name]["value"]):
                    pr_map[ex_name] = {"value": val, "measurement": pr.get("measurement", "kg")}
        for ex_name, d in pr_map.items():
            prs.append({"exercise": ex_name, "max_value": d["value"], "unit": d["measurement"]})

    balance_data = backend_client.get("/analytics/muscle-balance", {"days": 90})
    balance_list = balance_data if isinstance(balance_data, list) else []
    muscle_balance: dict = {}
    for entry in balance_list:
        m = entry.get("muscle")
        vol = entry.get("volume") or 0
        muscle_balance[m] = round(muscle_balance.get(m, 0.0) + vol, 1)

    return {
        "duration_weeks": weeks,
        "focus_muscle_groups": focus_groups,
        "goal": goal,
        "intensity_level": intensity_level,
        "exercises_by_muscle": exercises_by_muscle,
        "personal_records": prs,
        "muscle_balance": muscle_balance,
    }


def get_overtraining_risk_assessment(args: dict, user_id: str, db) -> dict:
    """Assess overtraining risk based on volume, HR and sleep trends."""
    days: int = int(args.get("days", 14))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = now - timedelta(days=days)
    mid = now - timedelta(days=days // 2)

    recent_data = backend_client.get("/workouts", {"start_date": mid.isoformat()})
    prev_data = backend_client.get("/workouts", {"start_date": cutoff.isoformat(), "end_date": mid.isoformat()})

    recent_workouts = recent_data if isinstance(recent_data, list) else []
    prev_workouts = prev_data if isinstance(prev_data, list) else []

    recent_volume = _volume_from_workouts(recent_workouts)
    previous_volume = _volume_from_workouts(prev_workouts)
    recent_count = len(recent_workouts)
    previous_count = len(prev_workouts)

    risk_factors = []
    if previous_volume > 0 and recent_volume > previous_volume * 1.2:
        risk_factors.append(
            f"Aumento de volumen >20% ({previous_volume:.0f} → {recent_volume:.0f} kg)"
        )

    health_data = backend_client.get("/health/daily", {"days": days})
    health_rows = sorted(
        [r for r in (health_data if isinstance(health_data, list) else [])
         if (r.get("resting_heart_rate") or 0) > 0],
        key=lambda r: r.get("date", ""),
    )
    if len(health_rows) >= 4:
        half = len(health_rows) // 2
        first_hr = sum(r["resting_heart_rate"] for r in health_rows[:half]) / half
        last_hr = sum(r["resting_heart_rate"] for r in health_rows[half:]) / (len(health_rows) - half)
        if last_hr > first_hr * 1.05:
            risk_factors.append(
                f"FC en reposo en aumento ({first_hr:.0f} → {last_hr:.0f} bpm)"
            )

    sleep_data = backend_client.get("/health/sleep", {"days": days})
    sleep_rows = [
        s for s in (sleep_data if isinstance(sleep_data, list) else [])
        if s.get("efficiency") is not None
    ]
    avg_eff = None
    if sleep_rows:
        avg_eff = sum(r["efficiency"] for r in sleep_rows) / len(sleep_rows)
        if avg_eff < 80:
            risk_factors.append(f"Eficiencia de sueño baja ({avg_eff:.0f}%)")

    if len(risk_factors) >= 3:
        risk_level = "alto"
    elif len(risk_factors) >= 1:
        risk_level = "moderado"
    else:
        risk_level = "bajo"

    recommendations = []
    combined = " ".join(risk_factors).lower()
    if "volumen" in combined:
        recommendations.append("Reducir el volumen de entrenamiento un 20% esta semana.")
    if "sueño" in combined:
        recommendations.append("Priorizar descanso: mínimo 7-8 horas de sueño.")
    if "FC" in " ".join(risk_factors):
        recommendations.append("Tomar una semana de descarga o actividad ligera.")
    if not recommendations:
        recommendations.append("Mantener la rutina actual. Los indicadores son positivos.")

    return {
        "risk_level": risk_level,
        "risk_factors": risk_factors,
        "recommendations": recommendations,
        "data_summary": {
            "recent_workout_count": recent_count,
            "previous_workout_count": previous_count,
            "recent_volume_kg": round(recent_volume, 1),
            "previous_volume_kg": round(previous_volume, 1),
            "avg_sleep_efficiency": round(avg_eff, 1) if avg_eff is not None else None,
        },
    }


# ---------------------------------------------------------------------------
# Training analytics (workout frequency, volume trend, session durations)
# ---------------------------------------------------------------------------


def get_workout_frequency(args: dict, user_id: str, db) -> dict:
    """Workouts per ISO week (zero-filled) plus total and weekly average."""
    days = _bounded_days(args, 90)
    data = backend_client.get("/analytics/workout-frequency", {"days": days})
    if backend_client.is_error(data):
        return data
    weeks = [{"week": p.get("week"), "count": p.get("count", 0)}
             for p in (data if isinstance(data, list) else [])]
    total = sum(w["count"] for w in weeks)
    avg = round(total / len(weeks), 1) if weeks else 0.0
    return {"weeks": weeks, "total_workouts": total, "avg_per_week": avg, "period_days": days}


def get_volume_trend(args: dict, user_id: str, db) -> dict:
    """Total training volume (kg) per session, chronologically, with totals."""
    days = _bounded_days(args, 90)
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


def get_session_durations(args: dict, user_id: str, db) -> dict:
    """Duration in minutes of each session, with average, min and max."""
    days = _bounded_days(args, 90)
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


def get_workout_detail(args: dict, user_id: str, db) -> dict:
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
        "date": start[:16].replace("T", " ") if start else "",
        "duration_min": _duration_min_from_workout(w),
        "exercises": _group_sets(w),
        "health": health_dict,
    }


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


def _fold(text) -> str:
    """Lower case without accents, for matching what a person typed."""
    return "".join(c for c in unicodedata.normalize("NFD", str(text or "").lower()) if not unicodedata.combining(c))


def search_exercises(args: dict, user_id: str, db) -> dict:
    """Find exercises by text (any language, accents ignored) and/or muscle.

    Returns the resolver's verdict on the text (matched, ambiguous or unknown) and the catalog entries
    whose name contains it.
    """
    lang = lang_param(args.get("lang"))
    if "error" in lang:
        return lang
    query = str(args.get("query") or "").strip()
    muscle = _fold(str(args.get("muscle") or "").strip())
    if not query and not muscle:
        return {"error": "query or muscle is required"}

    result: dict = {}
    if query:
        resolved = backend_client.get("/exercises/resolve", {"text": query[:200], **lang})
        if backend_client.is_error(resolved):
            return resolved
        status = resolved.get("status") if isinstance(resolved, dict) else None
        result["resolution"] = {"status": status}
        if status == "matched":
            result["resolution"]["exercise"] = label(resolved.get("exercise") or {})
        elif status == "ambiguous":
            result["resolution"]["candidates"] = [label(c) for c in resolved.get("candidates") or []]

    data = backend_client.get("/exercises", lang or None)
    if backend_client.is_error(data):
        return data
    needle = _fold(query)
    matches = []
    for ex in (data if isinstance(data, list) else []):
        muscle_name = (ex.get("muscle") or {}).get("name") or ""
        names = _fold(f"{label(ex)} {ex.get('name', '')} {ex.get('slug', '')}")
        if needle and needle not in names:
            continue
        if muscle and muscle not in _fold(muscle_name):
            continue
        matches.append({"name": label(ex), "muscle": muscle_name or None, "tracking_type": ex.get("tracking_type")})
    result["total_matches"] = len(matches)
    result["matches"] = matches[:MAX_SEARCH_MATCHES]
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
