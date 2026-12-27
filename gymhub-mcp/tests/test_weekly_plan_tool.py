"""propose_weekly_plan: the model composes a plan, the tool checks it and writes nothing (spec 5.2)."""

from datetime import date, timedelta

import pytest
from card_schema import validate
from resolve_fixtures import RESOLVE, ambiguous, matched, unknown

import card_tools
import server

BENCH_ID = "11111111-1111-4111-8111-111111111111"


def _monday(weeks_ahead: int = 1) -> str:
    today = date.today()
    return (today - timedelta(days=today.weekday()) + timedelta(weeks=weeks_ahead)).isoformat()


def _bench(tracking_type="weight_reps"):
    return matched({"id": BENCH_ID, "name": "Press Banca", "slug": "press-banca", "muscle_id": "m1",
                    "muscle": {"id": "m1", "name": "pecho"}, "tracking_type": tracking_type})


def _day(weekday=0, exercises=None, **over):
    exercises = exercises or [{"exercise_name": "press banca", "sets": [{"reps": 8, "weight_kg": 80}]}]
    return {"weekday": weekday, "start_time": "18:30", "duration_min": 75, "title": "Push",
            "exercises": exercises, **over}


def _propose(**over):
    args = {"title": "Week 1", "start_date": _monday(), "days": [_day()], "notes": None, **over}
    return card_tools.propose_weekly_plan(args)


def test_a_plan_becomes_a_card_with_real_exercises_and_concrete_dates(fake):
    fake.set(RESOLVE, _bench())
    out = _propose(days=[_day(0), _day(3)], notes="Deload next week")

    card = validate(out["card"])
    assert card["kind"] == "weekly_plan"
    first, second = card["data"]["days"]
    assert first["date"] == _monday()
    assert second["date"] == (date.fromisoformat(_monday()) + timedelta(days=3)).isoformat()
    assert (first["start_time"], first["end_time"]) == ("18:30", "19:45")
    assert first["exercises"] == [{
        "exercise_id": BENCH_ID, "name": "Press Banca", "tracking_type": "weight_reps",
        "sets": [{"reps": 8, "weight_kg": 80.0}],
    }]
    assert card["data"]["notes"] == "Deload next week"
    assert "2" in out["summary"] and "Push" in out["summary"]
    assert [method for method, _, _ in fake.calls if method != "GET"] == []


@pytest.mark.parametrize("answer", [ambiguous(), unknown()], ids=["ambiguous", "unknown"])
def test_an_exercise_that_is_not_certain_gives_no_card(fake, answer):
    fake.set(RESOLVE, answer)
    out = _propose()
    assert "error" in out and "card" not in out


@pytest.mark.parametrize("over", [
    {"start_date": _monday(-2)},
    {"start_date": (date.fromisoformat(_monday()) + timedelta(days=1)).isoformat()},
    {"start_date": "next monday"},
    {"title": " "},
    {"days": []},
    {"days": [_day(n % 7) for n in range(8)]},
    {"days": [_day(7)]},
    {"days": [_day(start_time="25:00")]},
    {"days": [_day(start_time="23:30")]},
    {"days": [_day(duration_min=0)]},
    {"days": [_day(exercises=[{"exercise_name": "press banca", "sets": [{"reps": 8, "weight_kg": 80}]}] * 13)]},
    {"days": [_day(exercises=[{"exercise_name": "press banca", "sets": [{"reps": 8, "weight_kg": 80}] * 11}])]},
    {"days": [_day(exercises=[{"exercise_name": "press banca", "sets": []}])]},
    {"days": [_day(exercises=[{"exercise_name": "press banca", "sets": [{"duration_s": 60}]}])]},
    {"days": [_day(exercises=[{"exercise_name": "press banca", "sets": [{"value": "80"}]}])]},
], ids=[
    "past", "not-monday", "not-a-date", "no-title", "no-days", "8-days", "weekday-7", "bad-time",
    "past-midnight", "no-duration", "13-exercises", "11-sets", "no-sets", "wrong-set-fields", "legacy-set",
])
def test_an_invalid_plan_is_an_error_and_no_card(fake, over):
    fake.set(RESOLVE, _bench())
    out = _propose(**over)
    assert "error" in out and "card" not in out


def test_the_tool_asks_for_the_fine_muscle_groups_from_the_catalog():
    doc = server.propose_weekly_plan.__doc__

    for group in ("cuádriceps", "femoral", "glúteos", "gemelos", "aductores", "abductores", "antebrazo"):
        assert group in doc
    assert "list_exercises" in doc


def test_the_tool_is_called_right_away_and_its_button_is_not_named():
    doc = server.propose_weekly_plan.__doc__

    assert "en el mismo turno" in doc
    assert "sin escribirlo antes en texto" in doc
    assert "no cites su texto" in doc
