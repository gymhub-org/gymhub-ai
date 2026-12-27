"""Card tools: build the DATA of a chat card from the backend. They are read-only.

A card tool answers ``{"summary": ..., "card": {kind, version, data}}``. The ai-server validates the card,
shows it and stores it; the model only gets the summary back, so it can comment the card without being able
to change its numbers. Nothing here writes: there is no POST, PUT or DELETE in this module (a test checks it),
because a card can only *propose*; any write happens later, in the browser, on the user's click.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import NoReturn

import backend_client
from exercise_resolution import resolve_exercise
from set_fields import build_set, check_for_type
from tool_helpers import bounded_days

MAX_PERIOD_DAYS = 365
MAX_POINTS = 400
MAX_TEXT = 200
MAX_NOTES = 500
MAX_PLAN_DAYS = 7
MAX_DAY_EXERCISES = 12
MAX_EXERCISE_SETS = 10
MAX_DAY_MINUTES = 1440
_MARKUP = re.compile(r"<[^>]*>|https?://\S+|www\.\S+", re.IGNORECASE)


def _num(value: float) -> str:
    """``1000.0`` -> ``1000``; ``12.34`` -> ``12.3``."""
    rounded = round(float(value), 1)
    return str(int(rounded)) if rounded == int(rounded) else str(rounded)


def _trend(values: list[float]) -> str:
    """``up``, ``down`` or ``flat``: the second half of the series against the first (5% band)."""
    if len(values) < 2:
        return "flat"
    mid = len(values) // 2
    first, second = values[:mid], values[mid:]
    a, b = sum(first) / len(first), sum(second) / len(second)
    if a == 0:
        return "up" if b > 0 else "flat"
    change = (b - a) / a
    return "up" if change > 0.05 else "down" if change < -0.05 else "flat"


def _plain(text, limit: int = MAX_TEXT) -> str:
    """Model-written text as a plain, short line (no markup, no URLs); ``""`` when nothing is left."""
    return " ".join(_MARKUP.sub("", str(text or "")).split())[:limit].strip()


def _volume_trend(rows: list[dict], days: int) -> tuple[list[dict], str]:
    points = [{"date": str(p.get("date", ""))[:10], "volume": p.get("volume", 0.0),
               "volume_kind": p.get("volume_kind")} for p in rows]
    if not points:
        return points, f"Volume per session, last {days} days: no data."
    vols = [p["volume"] for p in points]
    first, last = vols[0], vols[-1]
    pct = f"{round((last - first) / first * 100):+d}%" if first else "n/a"
    return points, (
        f"Volume per session, last {days} days: {len(points)} sessions, from {_num(first)} kg to "
        f"{_num(last)} kg ({pct}), peak {_num(max(vols))} kg, trend {_trend(vols)}."
    )


def _muscle_balance(rows: list[dict], days: int) -> tuple[list[dict], str]:
    points = []
    for p in rows:
        point = {"week": str(p.get("week", ""))[:10], "muscle": p.get("muscle"), "volume": p.get("volume", 0.0)}
        if p.get("muscle_display_name"):
            point["muscle_display_name"] = p["muscle_display_name"]
        points.append(point)
    if not points:
        return points, f"Volume per muscle, last {days} days: no data."
    totals: dict[str, float] = {}
    for p in points:
        name = p.get("muscle_display_name") or p["muscle"]
        totals[name] = totals.get(name, 0.0) + p["volume"]
    ranked = sorted(totals.items(), key=lambda kv: kv[1], reverse=True)
    listing = ", ".join(f"{name} {_num(total)} kg" for name, total in ranked)
    return points, f"Volume per muscle, last {days} days: {listing}."


def _workout_frequency(rows: list[dict], days: int) -> tuple[list[dict], str]:
    points = [{"week": str(p.get("week", ""))[:10], "count": p.get("count", 0)} for p in rows]
    if not points:
        return points, f"Workouts per week, last {days} days: no data."
    counts = [p["count"] for p in points]
    total = sum(counts)
    return points, (
        f"Workouts per week, last {days} days: {total} workouts in {len(points)} weeks, average "
        f"{_num(total / len(points))} per week, trend {_trend(counts)}."
    )


def _session_duration(rows: list[dict], days: int) -> tuple[list[dict], str]:
    points = [{"date": str(p.get("date", ""))[:10], "duration_min": p.get("duration_min", 0.0)} for p in rows]
    if not points:
        return points, f"Session duration, last {days} days: no data."
    mins = [p["duration_min"] for p in points]
    return points, (
        f"Session duration, last {days} days: {len(points)} sessions, average "
        f"{_num(sum(mins) / len(mins))} min (min {_num(min(mins))}, max {_num(max(mins))})."
    )


# chart_id -> (backend route, builder of (points, summary)). Titles and alts are the model's (in the user's
# language); when it gives none the ai-server fills them, because only it knows the locale.
CHARTS = {
    "volume_trend": ("/analytics/volume-trend", _volume_trend),
    "muscle_balance": ("/analytics/muscle-balance", _muscle_balance),
    "workout_frequency": ("/analytics/workout-frequency", _workout_frequency),
    "session_duration": ("/analytics/session-durations", _session_duration),
}


def show_chart(args: dict) -> dict:
    """Card with one of the user's analytics charts (read-only)."""
    chart_id = args.get("chart_id")
    if not isinstance(chart_id, str) or chart_id not in CHARTS:
        return {"error": f"chart_id must be one of: {', '.join(CHARTS)}"}
    route, build = CHARTS[chart_id]
    days = min(bounded_days(args, 90), MAX_PERIOD_DAYS)

    data = backend_client.get(route, {"days": days})
    if backend_client.is_error(data):
        return data
    points, summary = build(data if isinstance(data, list) else [], days)
    points = points[-MAX_POINTS:]

    data = {
        "chart_id": chart_id,
        "period_days": days,
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "points": points,
    }
    title, alt = _plain(args.get("title")), _plain(args.get("alt"))
    if title:
        data["title"] = title
    if alt:
        data["alt"] = alt
    return {"summary": summary, "card": {"kind": "chart", "version": 1, "data": data}}


class _PlanError(Exception):
    """Why a proposed plan cannot become a card; ``answer`` is what the tool returns to the model."""

    def __init__(self, answer: dict):
        super().__init__(answer["error"])
        self.answer = answer


def _fail(message: str) -> NoReturn:
    raise _PlanError({"error": message})


def _bounded_list(value, limit: int, what: str) -> list:
    if not isinstance(value, list) or not 1 <= len(value) <= limit or not all(isinstance(v, dict) for v in value):
        _fail(f"{what}: between 1 and {limit} are needed.")
    return value


def _plan_sets(entry: dict, tracking_type: str, name: str) -> list[dict]:
    sets = []
    for number, proposed in enumerate(_bounded_list(entry.get("sets"), MAX_EXERCISE_SETS, f"sets of {name}"), 1):
        fields = build_set(proposed)
        if "error" in fields:
            _fail(f"{name}, set {number}: {fields['error']}")
        if "value" in fields:
            _fail(f"{name}, set {number}: a plan takes reps, weight_kg, duration_s or distance_m, not value.")
        misfit = check_for_type(tracking_type, fields)
        if misfit:
            _fail(f"{name}, set {number}: {misfit}")
        sets.append(fields)
    return sets


def _plan_exercise(entry: dict, resolved: dict) -> dict:
    name = str(entry.get("exercise_name") or "").strip()
    if name not in resolved:
        found = resolve_exercise(name)
        if "error" in found:
            raise _PlanError(found)
        resolved[name] = found["exercise"]
    exercise = resolved[name]
    if not exercise.get("tracking_type"):
        _fail(f"{exercise['name']} cannot be planned: it has no tracking type.")
    return {
        "exercise_id": exercise["id"],
        "name": exercise["name"],
        "tracking_type": exercise["tracking_type"],
        "sets": _plan_sets(entry, exercise["tracking_type"], exercise["name"]),
    }


def _plan_day(day: dict, monday: date, resolved: dict) -> dict:
    weekday, minutes = day.get("weekday"), day.get("duration_min")
    if not isinstance(weekday, (int, float)) or weekday not in range(7):
        _fail("weekday must be 0 (Monday) to 6 (Sunday).")
    when = monday + timedelta(days=int(weekday))
    if when < datetime.now(timezone.utc).date():
        _fail(f"{when.isoformat()} is in the past: a plan is only for days to come.")
    try:
        start = datetime.combine(when, datetime.strptime(str(day.get("start_time")), "%H:%M").time())
    except ValueError:
        _fail("start_time must be HH:MM.")
    if not isinstance(minutes, (int, float)) or not 0 < minutes <= MAX_DAY_MINUTES:
        _fail("duration_min must be the minutes the session lasts.")
    end = start + timedelta(minutes=int(minutes))
    if end.date() != when:
        _fail("A session must end the same day it starts.")
    title = _plain(day.get("title"))
    if not title:
        _fail("Every day needs a title.")
    exercises = _bounded_list(day.get("exercises"), MAX_DAY_EXERCISES, f"exercises of {title}")
    return {
        "date": when.isoformat(),
        "start_time": start.strftime("%H:%M"),
        "end_time": end.strftime("%H:%M"),
        "title": title,
        "exercises": [_plan_exercise(e, resolved) for e in exercises],
    }


def propose_weekly_plan(args: dict) -> dict:
    """Card with a week of planned sessions. Nothing is written: the user adds it with the card's button."""
    title, notes = _plain(args.get("title")), _plain(args.get("notes"), MAX_NOTES)
    try:
        if not title:
            _fail("title is required.")
        try:
            monday = date.fromisoformat(str(args.get("start_date")))
        except ValueError:
            _fail("start_date must be the Monday of the week, YYYY-MM-DD.")
        if monday.weekday() != 0:
            _fail(f"start_date must be a Monday; {monday.isoformat()} is not.")
        resolved: dict = {}
        proposed = _bounded_list(args.get("days"), MAX_PLAN_DAYS, "days")
        days = [_plan_day(d, monday, resolved) for d in proposed]
    except _PlanError as exc:
        return exc.answer

    listing = "; ".join(f"{d['date']} {d['title']} ({len(d['exercises'])} exercises)" for d in days)
    data = {"title": title, **({"notes": notes} if notes else {}), "days": days}
    return {
        "summary": f"Plan '{title}', {len(days)} sessions, not added yet: {listing}.",
        "card": {"kind": "weekly_plan", "version": 1, "data": data},
    }
