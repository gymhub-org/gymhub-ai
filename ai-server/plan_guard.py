"""What the chat does with a rejected weekly plan: log why, and stop the model from retrying without end."""

import json

PLAN_TOOL = "propose_weekly_plan"
# The only words of a rejection that may be logged: the rest quotes the plan.
REASONS = (
    "missing_field", "extra_field", "bad_value", "bad_list", "past_date",
    "not_found", "ambiguous", "no_tracking_type", "backend_error",
)
_STOP = (
    "The plan was rejected too many times: do not call propose_weekly_plan again. "
    "Explain to the user, in words and in their language, what prevents the plan."
)
REFUSED = json.dumps({"error": _STOP})


def _parsed(result_text: str) -> dict:
    try:
        result = json.loads(result_text)
    except ValueError:
        return {"error": result_text}
    return result if isinstance(result, dict) else {"error": result_text}


def reason_codes(result_text: str) -> str:
    reasons = _parsed(result_text).get("reasons")
    known = [r for r in reasons if r in REASONS] if isinstance(reasons, list) else []
    return ",".join(known) or "tool_error"


def with_stop_notice(result_text: str) -> str:
    return json.dumps({**_parsed(result_text), "stop": _STOP}, ensure_ascii=False)
