"""Helpers shared by the read tools: day windows, set parsing and grouping of a workout."""

import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

# ``workout_state`` is shared with the other process.
sys.path.append(str(Path(__file__).resolve().parents[1] / "shared"))

from workout_state import was_done  # noqa: E402


def days_cutoff_str(days: int) -> str:
    """YYYY-MM-DD cutoff `days` days ago (UTC, naive)."""
    return (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days)).strftime("%Y-%m-%d")


MAX_DAYS = 3650


def bounded_days(args: dict, default: int) -> int:
    """Read ``days`` from tool args and clamp it to [1, MAX_DAYS]."""
    try:
        days = int(args.get("days", default))
    except (TypeError, ValueError):
        days = default
    return max(1, min(days, MAX_DAYS))


def session_status(w: dict) -> str:
    """``done``, or ``planned`` for a session that was not done (still to come, or missed)."""
    return "done" if was_done(w) else "planned"


def done_only(data) -> list:
    """The sessions of a ``GET /workouts`` answer that were done; ``[]`` for an error envelope."""
    return [w for w in data if was_done(w)] if isinstance(data, list) else []


def parse_exercise_value(value_str: str) -> float:
    """Return the numeric weight stored in an ExerciseSet value.

    Normalises Spanish decimal comma. Non-numeric values yield 0.0.
    """
    m = re.match(r"\s*(\d+\.?\d*)", value_str.replace(",", "."))
    return float(m.group(1)) if m else 0.0


def duration_min_from_workout(w: dict) -> float | None:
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


def group_sets(w: dict) -> dict:
    """Group exercise sets by exercise name into {name: ['80 kg', ...]}."""
    exercises: dict = {}
    for s in w.get("exercise_sets", []):
        ex = s.get("exercise") or {}
        name = ex.get("name", "Unknown")
        label = f"{s.get('value', '')} {s.get('measurement', '')}".strip()
        exercises.setdefault(name, []).append(label)
    return exercises


def volume_from_workouts(workouts_list: list) -> float:
    """Sum parsed weight values across all sets in a list of REST workout dicts."""
    total = 0.0
    for w in workouts_list:
        for s in w.get("exercise_sets", []):
            total += parse_exercise_value(s.get("value", ""))
    return total
