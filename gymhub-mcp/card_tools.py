"""Card tools: build the DATA of a chat card from the backend. They are read-only.

A card tool answers ``{"summary": ..., "card": {kind, version, data}}``. The ai-server validates the card,
shows it and stores it; the model only gets the summary back, so it can comment the card without being able
to change its numbers. Nothing here writes: there is no POST, PUT or DELETE in this module (a test checks it),
because a card can only *propose*; any write happens later, in the browser, on the user's click.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Callable, NoReturn
from urllib.parse import quote

import backend_client
from exercise_resolution import label, resolve_exercise
from set_fields import SET_FIELDS, build_set, check_for_type, describe_set
from tool_helpers import bounded_days, duration_min_from_workout
from workout_state import was_done

MAX_PERIOD_DAYS = 365
MAX_POINTS = 400
MAX_TEXT = 200
MAX_NOTES = 500
MAX_PLAN_DAYS = 7
MAX_DAY_EXERCISES = 12
MAX_EXERCISE_SETS = 10
MAX_DAY_MINUTES = 1440
MAX_SUMMARY_EXERCISES = 30
MAX_REPLIES = 4
REPLY_LIMITS = {"label": 40, "message": 200}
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


def _span(values: list[float], unit: str) -> str:
    """The facts of a series the model comments: first, last, extremes and trend."""
    return (
        f"from {_num(values[0])} {unit} to {_num(values[-1])} {unit}, min {_num(min(values))} {unit}, "
        f"max {_num(max(values))} {unit}, trend {_trend(values)}"
    )


def _by_date(rows: list[dict]) -> list[dict]:
    """Oldest first, so that first, last and trend mean what they say."""
    return sorted(rows, key=lambda row: str(row.get("date", "")))


def _weight_progress(rows: list[dict], days: int, name: str) -> tuple[list[dict], str]:
    points = [{"date": str(p.get("date", ""))[:10], "value": p.get("value"), "metric": p.get("metric"),
               "unit": p.get("unit")} for p in _by_date(rows) if p.get("value") is not None]
    if not points:
        return points, f"Progress of {name}, last {days} days: no data."
    values = [float(str(p["value"])) for p in points]
    return points, (
        f"Progress of {name} ({points[-1]['metric']}), last {days} days: {len(points)} sessions, "
        f"{_span(values, str(points[-1]['unit']))}."
    )


def _sleep(rows: list[dict], days: int) -> tuple[list[dict], str]:
    points = []
    for row in _by_date(rows):
        # The time asleep, as the app charts it; the time in bed when the provider gives no stages.
        minutes: float = row.get("minutes_asleep") or round((row.get("duration_ms") or 0) / 60_000)
        if minutes <= 0:
            continue
        point: dict = {"date": str(row.get("date", ""))[:10], "duration_min": minutes}
        if row.get("efficiency") is not None:
            point["efficiency"] = row["efficiency"]
        points.append(point)
    if not points:
        return points, f"Sleep, last {days} days: no data."
    hours = [p["duration_min"] / 60 for p in points]
    return points, f"Sleep, last {days} days: {len(points)} nights, {_span(hours, 'h')}."


# chart_id -> (backend route, builder of (points, summary)). Titles and alts are the model's (in the user's
# language); when it gives none the ai-server fills them, because only it knows the locale.
CHARTS: dict[str, tuple[str, Callable[..., tuple[list[dict], str]]]] = {
    "volume_trend": ("/analytics/volume-trend", _volume_trend),
    "muscle_balance": ("/analytics/muscle-balance", _muscle_balance),
    "workout_frequency": ("/analytics/workout-frequency", _workout_frequency),
    "session_duration": ("/analytics/session-durations", _session_duration),
    "weight_progress": ("/analytics/weight-progress", _weight_progress),
    "sleep": ("/health/sleep", _sleep),
}


def show_chart(args: dict) -> dict:
    """Card with one of the user's analytics charts (read-only)."""
    chart_id = args.get("chart_id")
    if not isinstance(chart_id, str) or chart_id not in CHARTS:
        # "sleep" is not listed: it is only offered to users who consented to health data (ai-server).
        return {"error": f"chart_id must be one of: {', '.join(name for name in CHARTS if name != 'sleep')}"}
    route, build = CHARTS[chart_id]
    days = min(bounded_days(args, 90), MAX_PERIOD_DAYS)

    params: dict = {"days": days}
    extra: tuple = ()
    if chart_id == "weight_progress":
        name = str(args.get("exercise_name") or "").strip()
        if not name:
            return {"error": "exercise_name is required for weight_progress"}
        found = resolve_exercise(name)
        if "error" in found:
            return found
        params["exercise_id"] = found["exercise"]["id"]
        extra = (found["exercise"]["name"],)

    data = backend_client.get(route, params)
    if backend_client.is_error(data):
        return data
    points, summary = build(data if isinstance(data, list) else [], days, *extra)
    points = points[-MAX_POINTS:]

    data = {
        "chart_id": chart_id,
        "period_days": days,
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "points": points,
    }
    if chart_id == "weight_progress" and points:
        data.update(metric=points[-1]["metric"], unit=points[-1]["unit"])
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


def show_pr(args: dict) -> dict:
    """Card with the user's record in one exercise (read-only)."""
    found = resolve_exercise(args.get("exercise_name"))
    if "error" in found:
        return found
    exercise = found["exercise"]
    lifts = backend_client.get("/analytics/max-lifts")
    if backend_client.is_error(lifts):
        return lifts
    record = next((p for p in lifts if p.get("exercise_id") == exercise["id"]), None)
    if record is None:
        return {"error": f"There is no record of {exercise['name']} yet."}

    data = {
        "exercise_id": exercise["id"],
        "name": exercise["name"],
        "metric": record.get("metric", "weight_kg"),
        "value": record["max_value"],
        "unit": record.get("measurement", "kg"),
        "achieved_at": str(record.get("date", ""))[:10],
    }
    return {
        "summary": f"Record in {data['name']}: {_num(data['value'])} {data['unit']} on {data['achieved_at']}.",
        "card": {"kind": "pr", "version": 1, "data": data},
    }


def _last_done_workout() -> dict:
    """The newest workout that was done; a planned session that was missed is not one."""
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat()
    workouts = backend_client.get("/workouts", {"end_date": now})
    if backend_client.is_error(workouts):
        return workouts
    return next((w for w in workouts if was_done(w)), {"error": "There are no workouts done yet."})


def _set_text(stored: dict) -> str:
    typed = {k: stored[k] for k in SET_FIELDS if stored.get(k) is not None}
    return describe_set(typed or {"value": stored.get("value", ""), "measurement": stored.get("measurement", "")})


def show_workout_summary(args: dict) -> dict:
    """Card with what was done in one workout, or in the last one (read-only, no health data)."""
    workout_id = str(args.get("workout_id") or "").strip()
    if workout_id:
        workout = backend_client.get(f"/workouts/{quote(workout_id, safe='')}")
    elif args.get("last"):
        workout = _last_done_workout()
    else:
        return {"error": "Give a workout_id, or last: true for the last workout."}
    if backend_client.is_error(workout):
        return workout
    if not was_done(workout):
        return {"error": "That session is planned and was not done: there is nothing to summarise."}
    lifts = backend_client.get("/analytics/max-lifts")
    if backend_client.is_error(lifts):
        return lifts

    day = str(workout.get("start_time", ""))[:10]
    records = {p.get("exercise_id") for p in lifts if str(p.get("date", ""))[:10] == day}
    grouped: dict = {}
    volume = 0.0
    for stored in workout.get("exercise_sets", []):
        exercise = grouped.setdefault(stored.get("exercise_id"), {"name": "", "sets": []})
        exercise["name"] = exercise["name"] or _plain(label(stored.get("exercise") or {}))
        exercise["sets"].append(_set_text(stored))
        volume += (stored.get("reps") or 0) * (stored.get("weight_kg") or 0)
    exercises = [
        {"name": e["name"], "sets_text": _plain("; ".join(e["sets"])), "is_pr": exercise_id in records}
        for exercise_id, e in list(grouped.items())[:MAX_SUMMARY_EXERCISES]
    ]

    title = _plain(workout.get("title"))
    data = {"workout_id": workout.get("id"), "title": title, "date": day, "exercises": exercises}
    # From the clock of the workout only: the provider's duration is health data.
    duration = duration_min_from_workout({**workout, "health_data": None})
    if duration is not None:
        data["duration_min"] = round(duration)
    if volume:
        data["volume_kg"] = volume
    marked = sum(e["is_pr"] for e in exercises)
    return {
        "summary": f"Workout '{title}' of {day}: {len(exercises)} exercises, {_num(volume)} kg, {marked} records.",
        "card": {"kind": "workout_summary", "version": 1, "data": data},
    }


def suggest_replies(args: dict) -> dict:
    """Card with chips the user can tap to send that message."""
    items = args.get("items")
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_REPLIES:
        return {"error": f"items: between 1 and {MAX_REPLIES} are needed."}
    replies = []
    for item in items:
        reply = {}
        for field, limit in REPLY_LIMITS.items():
            text = str((item.get(field) if isinstance(item, dict) else None) or "").strip()
            # Not cleaned up: a chip sends its message as the user's, so it is all or nothing.
            if not text or len(text) > limit or _MARKUP.search(text):
                return {"error": f"Each item needs a plain {field} of 1 to {limit} characters."}
            reply[field] = text
        replies.append(reply)
    return {
        "summary": f"Quick replies offered: {', '.join(r['label'] for r in replies)}.",
        "card": {"kind": "quick_replies", "version": 1, "data": {"items": replies}},
    }
