"""Card tools: build the DATA of a chat card from the backend. They are read-only.

A card tool answers ``{"summary": ..., "card": {kind, version, data}}``. The ai-server validates the card,
shows it and stores it; the model only gets the summary back, so it can comment the card without being able
to change its numbers. Nothing here writes: there is no POST, PUT or DELETE in this module (a test checks it),
because a card can only *propose*; any write happens later, in the browser, on the user's click.
"""

import re
from datetime import datetime, timezone

import backend_client
from tool_helpers import bounded_days

MAX_PERIOD_DAYS = 365
MAX_POINTS = 400
MAX_TEXT = 200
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


def _plain(text, default: str) -> str:
    """Model-written text as a plain, short line (no markup, no URLs); ``default`` when nothing is left."""
    cleaned = " ".join(_MARKUP.sub("", str(text or "")).split())[:MAX_TEXT].strip()
    return cleaned or default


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


# chart_id -> (backend route, neutral title, neutral alt, builder of (points, summary))
CHARTS = {
    "volume_trend": ("/analytics/volume-trend", "Training volume", "Training volume per session over time",
                     _volume_trend),
    "muscle_balance": ("/analytics/muscle-balance", "Muscle balance", "Training volume per muscle group by week",
                       _muscle_balance),
    "workout_frequency": ("/analytics/workout-frequency", "Workouts per week",
                          "Number of workouts per week over time", _workout_frequency),
    "session_duration": ("/analytics/session-durations", "Session duration",
                         "Duration of each training session over time", _session_duration),
}


def show_chart(args: dict) -> dict:
    """Card with one of the user's analytics charts (read-only)."""
    chart_id = args.get("chart_id")
    if not isinstance(chart_id, str) or chart_id not in CHARTS:
        return {"error": f"chart_id must be one of: {', '.join(CHARTS)}"}
    route, default_title, default_alt, build = CHARTS[chart_id]
    days = min(bounded_days(args, 90), MAX_PERIOD_DAYS)

    data = backend_client.get(route, {"days": days})
    if backend_client.is_error(data):
        return data
    points, summary = build(data if isinstance(data, list) else [], days)
    points = points[-MAX_POINTS:]

    return {
        "summary": summary,
        "card": {
            "kind": "chart",
            "version": 1,
            "data": {
                "chart_id": chart_id,
                "title": _plain(args.get("title"), default_title),
                "alt": _plain(args.get("alt"), default_alt),
                "period_days": days,
                "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "points": points,
            },
        },
    }
