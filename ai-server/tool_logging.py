"""What the log says about a tool call.

Arguments and results can carry health data (a weight, the text of a memory), so INFO gets only the tool
name, its duration and its outcome. The arguments go to DEBUG, masked.
"""

import json
import re

# Arguments that identify or bound a request. Every other value is free text or a measurement.
_PLAIN_KEYS = frozenset({
    "chart_id", "date", "days", "duration_weeks", "end_date", "end_time", "intensity_level", "lang",
    "limit", "metric1", "metric2", "start_date", "start_time", "workout_id",
})
# An id, a date or an enum value: no spaces, so a sentence sent in one of those fields is still masked.
_PLAIN_VALUE = re.compile(r"[\w:+.\-]{1,40}")


def mask_args(value, key: str | None = None):
    """A copy of ``value`` safe to log: only identifiers, dates, enums and window sizes are kept."""
    if isinstance(value, dict):
        return {k: mask_args(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [mask_args(v, key) for v in value]
    if value is None or isinstance(value, bool):
        return value
    if key in _PLAIN_KEYS and _PLAIN_VALUE.fullmatch(str(value)):
        return value
    return "<number>" if isinstance(value, (int, float)) else "<text>"


def outcome(result_text: str) -> str:
    """``error`` when a tool result is an error envelope or not the JSON a tool returns, else ``ok``."""
    try:
        result = json.loads(result_text)
    except ValueError:
        return "error"
    return "error" if isinstance(result, dict) and "error" in result else "ok"
