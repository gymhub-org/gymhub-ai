"""Whether a workout was done, or only planned. Shared by the AI server and the MCP server."""

# The fields the app fills when a set is planned or logged today.
_PLANNABLE_FIELDS = ("reps", "duration_s", "distance_m")


def _counts_as_done(stored: dict) -> bool:
    """Completed, or a row from before sets had those fields: weight only, never ticked.

    The backend's analytics count those old rows without the tick too, so they are real history.
    """
    return bool(stored.get("is_completed")) or all(stored.get(k) is None for k in _PLANNABLE_FIELDS)


def was_done(workout: dict) -> bool:
    """True when a set counts as done, or the health provider measured the session."""
    return bool(workout.get("health_data")) or any(map(_counts_as_done, workout.get("exercise_sets") or []))
