"""Insight tools: correlation, trend, recovery, workout plan and overtraining risk, computed from backend data."""

import statistics
from datetime import datetime, timedelta, timezone

import backend_client
from exercise_resolution import label, resolve_exercise
from tool_helpers import days_cutoff_str, duration_min_from_workout, volume_from_workouts


# ---------------------------------------------------------------------------
# Advanced analysis tools (compute via REST data)
# ---------------------------------------------------------------------------


def analyze_performance_correlation(args: dict, user_id: str, db) -> dict:
    """Pearson correlation between two health/performance metrics."""
    metric1: str = args.get("metric1", "")
    metric2: str = args.get("metric2", "")
    days: int = int(args.get("days", 60))
    cutoff = days_cutoff_str(days)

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
                vol = volume_from_workouts([w])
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

    total_volume = volume_from_workouts(workouts)
    total_duration = 0.0
    for w in workouts:
        total_duration += (duration_min_from_workout(w) or 0)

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

    recent_volume = volume_from_workouts(recent_workouts)
    previous_volume = volume_from_workouts(prev_workouts)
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
