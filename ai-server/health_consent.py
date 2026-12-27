"""What may reach Gemini without the user's consent for health data.

Filtering happens here, in code: an instruction in the prompt is not a control. The tool list is an
allow-list, so a new tool stays hidden until someone decides it carries no health data.
"""

import json

AI_CHAT = "ai_chat"
AI_HEALTH_DATA = "ai_health_data"

# Training and catalog tools. Everything else (sleep, daily activity, body measurements, memories and the
# analyses built on them) needs ``ai_health_data``.
NON_HEALTH_TOOLS = frozenset({
    "add_set_to_workout", "create_workout", "generate_workout_plan", "get_analytics_summary",
    "get_exercise_detail", "get_exercise_frequency", "get_exercise_history", "get_exercise_media",
    "get_exercise_prs", "get_muscle_balance", "get_my_exercise_requests", "get_pending_cardio",
    "get_session_durations", "get_volume_trend", "get_weight_progress", "get_workout_count_in_period",
    "get_workout_detail", "get_workout_frequency", "get_workouts", "get_workouts_in_period",
    "list_exercises", "list_muscles", "predict_performance_trend", "propose_weekly_plan", "request_exercise",
    "search_exercises",
    "show_chart", "show_pr", "show_workout_summary", "suggest_replies", "sync_pending_cardio",
})

# Health fields that the training tools above return next to the training data.
_HEALTH_FIELDS = frozenset({
    "azm_cardio", "azm_fat_burn", "azm_peak", "body_fat_pct", "calories", "calories_out", "health",
    "health_data", "heart_rate_avg", "height_cm", "resting_heart_rate",
})


def _strip(value):
    if isinstance(value, dict):
        return {k: _strip(v) for k, v in value.items() if k not in _HEALTH_FIELDS}
    if isinstance(value, list):
        return [_strip(v) for v in value]
    return value


def strip_health(result_text: str) -> str:
    """A tool result without its health fields. Text that is not JSON carries no fields and is kept."""
    try:
        result = json.loads(result_text)
    except ValueError:
        return result_text
    return json.dumps(_strip(result), ensure_ascii=False)


def history_without_health(history: list[dict]) -> list[dict]:
    """Only the user's own messages: an earlier answer may quote health data, and nothing marks which did."""
    return [h for h in history if h.get("role") == "user"]
