"""What the tool loop writes to the log: no argument, value or error text of the user above DEBUG."""

import logging

import pytest

from tool_logging import mask_args
from tests.test_chat_generate import FakeGemini, FakeSession, Turn, call, chunk, stack, text  # noqa: F401

WEIGHT = 87.35
MEMORY_TEXT = "left shoulder injury since march"


def _visible_logs(caplog) -> str:
    """Everything a deployment with the default level would write, tracebacks included."""
    formatter = logging.Formatter()
    return "\n".join(formatter.format(r) for r in caplog.records if r.levelno >= logging.INFO)


async def test_log_weight_and_save_memory_leave_no_value_or_text_in_info_logs(stack, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    stack.install(FakeGemini([
        Turn(chunk(call("log_weight", {"date": "2026-03-01", "weight_kg": WEIGHT}),
                   call("save_memory", {"key": "injury", "value": MEMORY_TEXT}))),
        Turn(chunk(text("ok"))),
    ]))
    await stack.run()

    logs = _visible_logs(caplog)
    assert str(WEIGHT) not in logs and MEMORY_TEXT not in logs
    for name in ("log_weight", "save_memory"):
        assert any(f"tool {name} ok in " in r.getMessage() for r in caplog.records if r.levelno == logging.INFO)
    # The arguments are still traceable at DEBUG, but masked.
    debug_args = "\n".join(r.getMessage() for r in caplog.records if "args" in r.getMessage())
    assert "2026-03-01" in debug_args
    assert str(WEIGHT) not in debug_args and MEMORY_TEXT not in debug_args


@pytest.mark.parametrize("result", [
    RuntimeError(f"422: value '{MEMORY_TEXT}' is too long"),
    f'{{"error": "cannot store {MEMORY_TEXT}"}}',
])
async def test_a_failed_tool_is_reported_without_its_error_text(stack, caplog, monkeypatch, result):  # noqa: F811
    async def failing(self, name, args):
        if isinstance(result, BaseException):
            raise result
        return await original(self, name, args)

    original = FakeSession.call_tool
    monkeypatch.setattr(FakeSession, "call_tool", failing)
    if not isinstance(result, BaseException):
        original_init = FakeSession.__init__

        def init(self, read, write):
            original_init(self, read, write)
            self.results["save_memory"] = result

        monkeypatch.setattr(FakeSession, "__init__", init)
    caplog.set_level(logging.DEBUG)
    stack.install(FakeGemini([Turn(chunk(call("save_memory", {"value": MEMORY_TEXT}))), Turn(chunk(text("ok")))]))
    await stack.run()

    logs = _visible_logs(caplog)
    assert MEMORY_TEXT not in logs
    assert "tool save_memory error in " in logs


def test_masking_keeps_identifiers_and_hides_free_text_and_measurements():
    masked = mask_args({
        "workout_id": "a1b2-c3", "days": 30, "date": "2026-03-01", "exercise_name": "press",
        "weight_kg": 80.5, "body_fat_pct": None,
        "exercises": [{"exercise_name": "curl", "sets": [{"reps": 8}]}],
    })
    assert masked == {
        "workout_id": "a1b2-c3", "days": 30, "date": "2026-03-01", "exercise_name": "<text>",
        "weight_kg": "<number>", "body_fat_pct": None,
        "exercises": [{"exercise_name": "<text>", "sets": [{"reps": "<number>"}]}],
    }


def test_masking_hides_free_text_sent_in_an_identifier_field():
    assert mask_args({"date": "the day I hurt my knee"}) == {"date": "<text>"}
