"""propose_weekly_plan: what the model is told so that one retry is enough."""

import asyncio
from datetime import date, timedelta

import pytest
from resolve_fixtures import RESOLVE, ambiguous, matched, unknown

import card_tools
import server


def _monday() -> str:
    today = date.today()
    return (today - timedelta(days=today.weekday()) + timedelta(weeks=1)).isoformat()


def _exercise(tracking_type="weight_reps", name="Press Banca"):
    return matched({"id": "11111111-1111-4111-8111-111111111111", "name": name, "tracking_type": tracking_type})


def _day(sets=None, exercise=None, **over):
    exercise = exercise or {"exercise_name": "press banca", "sets": sets or [{"reps": 8, "weight_kg": 80}]}
    return {"weekday": 0, "start_time": "18:30", "duration_min": 75, "title": "Push", "exercises": [exercise], **over}


def _propose(*days, **over):
    return card_tools.propose_weekly_plan({"title": "Week 1", "start_date": _monday(), "days": list(days), **over})


@pytest.mark.parametrize("sets, reason, told", [
    ([{"repetitions": 8, "weight": 80}], "extra_field", "repetitions, weight"),
    ([{"reps": 8, "weight_kg": None}], "missing_field", "missing weight_kg"),
    ([{"reps": "8-10", "weight_kg": 80}], "bad_value", "reps must be a number"),
    ([{"reps": 8, "weight_kg": "80 kg"}], "bad_value", "weight_kg must be a number"),
    ([{"reps": 8, "weight_kg": 80, "duration_s": 30}], "extra_field", "do not take duration_s"),
    ([{"value": "80"}], "extra_field", "value"),
], ids=["other-names", "null", "range", "unit", "not-for-type", "legacy"])
def test_a_bad_set_says_what_is_wrong_and_which_fields_the_type_takes(fake, sets, reason, told):
    fake.set(RESOLVE, _exercise())
    out = _propose(_day(sets))

    assert "card" not in out
    assert reason in out["reasons"]
    for text in ("day 1", "exercise 1", "Press Banca", "set 1", "weight_reps", "reps and weight_kg", told):
        assert text in out["error"]


def test_an_unknown_field_is_never_dropped_in_silence(fake):
    fake.set(RESOLVE, _exercise("reps", "Dominadas"))
    out = _propose(_day([{"reps": 8, "weight": 20}]))

    assert "card" not in out and out["reasons"] == ["extra_field"]


def test_every_problem_of_the_plan_is_reported_at_once(fake):
    fake.set(RESOLVE, _exercise())
    out = _propose(
        _day([{"reps": 8}]),
        _day([{"reps": 8, "weight_kg": 80}], weekday=9, start_time="25:00", title=" "),
        _day(exercise={"exercise_name": "press banca", "sets": 4, "reps": 8}, weekday=2, duration_min="x"),
    )

    for text in ("day 1", "missing weight_kg", "day 2", "weekday", "start_time", "title", "day 3",
                 "duration_min", "not a count"):
        assert text in out["error"]
    assert set(out["reasons"]) == {"missing_field", "bad_value", "bad_list"}


def test_sets_with_the_same_problem_share_a_line_and_the_answer_is_bounded(fake):
    fake.set(RESOLVE, _exercise())
    worst = {"exercise_name": "press banca", "sets": [{"weight": 1}] * 10}
    out = _propose(*[_day(exercise=worst, weekday=n) for n in range(7)])
    assert "sets 1-10" in out["error"]

    many = [_day(weekday=n, start_time="x", duration_min=0, title="") for n in range(7)]
    out = _propose(*many)
    assert len(out["error"]) < 4000
    assert "more problems" in out["error"]


@pytest.mark.parametrize("answer, reason", [(unknown(), "not_found"), (ambiguous({"name": "Press Banca"}, {"name": "Press Inclinado"}), "ambiguous")])
def test_an_unresolved_name_is_reported_with_the_other_problems(fake, answer, reason):
    fake.set(RESOLVE, answer)
    out = _propose(_day(), _day(weekday=1, start_time="x"))

    assert {reason, "bad_value"} <= set(out["reasons"])
    assert "day 2" in out["error"]
    assert len([c for c in fake.calls if c[1] == "/exercises/resolve"]) == 1


def test_a_backend_failure_is_not_presented_as_a_problem_of_the_plan(fake):
    fake.set(RESOLVE, {"error": "Backend unavailable"})
    out = _propose(_day())

    assert out == {"error": "Backend unavailable", "reasons": ["backend_error"]}


@pytest.mark.parametrize("over, reason", [
    ({"start_date": "2020-01-06"}, "past_date"),
    ({"title": ""}, "missing_field"),
    ({"days": []}, "bad_list"),
])
def test_reason_codes_of_the_plan_as_a_whole(fake, over, reason):
    fake.set(RESOLVE, _exercise())
    args = {"title": "W", "start_date": _monday(), "days": [_day()], **over}

    assert reason in card_tools.propose_weekly_plan(args)["reasons"]


def test_the_schema_names_the_fields_of_days_exercises_and_sets():
    tool = next(t for t in asyncio.run(server.mcp.list_tools()) if t.name == "propose_weekly_plan")
    day = tool.inputSchema["properties"]["days"]["items"]
    exercise = day["properties"]["exercises"]["items"]
    one_set = exercise["properties"]["sets"]["items"]

    assert set(day["required"]) == {"weekday", "start_time", "duration_min", "title", "exercises"}
    assert set(exercise["required"]) == {"exercise_name", "sets"}
    assert set(one_set["properties"]) == {"reps", "weight_kg", "duration_s", "distance_m"}
    for tracking_type in ("weight_reps", "reps", "duration", "weight_duration", "cardio"):
        assert tracking_type in tool.description
