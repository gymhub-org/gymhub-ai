"""A ``weekly_plan`` card as the app sends it to ``POST /workouts/plans`` (spec 3.5 and 4.1).

The request is checked against the backend OpenAPI snapshot by ``FakeBackend``.
"""

from datetime import date, timedelta
from uuid import uuid4

import pytest
from card_schema import validate
from conftest import ContractViolation
from resolve_fixtures import RESOLVE, matched

import backend_client
import card_tools
import read_tools
from set_fields import SET_FIELDS
from workout_state import was_done

PLANS = "/workouts/plans"
EXERCISES = {
    "press banca": ("11111111-1111-4111-8111-111111111111", "weight_reps", {"reps": 8, "weight_kg": 80}),
    "plancha": ("22222222-2222-4222-8222-222222222222", "duration", {"duration_s": 60}),
    "cinta": ("33333333-3333-4333-8333-333333333333", "cardio", {"duration_s": 900, "distance_m": 2000}),
}


def _next_monday() -> str:
    today = date.today()
    return (today - timedelta(days=today.weekday()) + timedelta(weeks=1)).isoformat()


def _card(fake) -> dict:
    """A full week, one session a day, with every kind of set the tool accepts here."""
    fake.set_queue(RESOLVE, [
        matched({"id": id_, "name": name, "slug": id_, "muscle_id": "m1",
                 "muscle": {"id": "m1", "name": "pecho"}, "tracking_type": kind})
        for name, (id_, kind, _) in EXERCISES.items()
    ])
    exercises = [{"exercise_name": name, "sets": [sets] * 3} for name, (_, _, sets) in EXERCISES.items()]
    days = [{"weekday": n, "start_time": "18:00", "duration_min": 60, "title": f"Day {n + 1}",
             "exercises": exercises} for n in range(7)]
    out = card_tools.propose_weekly_plan({"title": "Week", "start_date": _next_monday(), "days": days})
    return validate(out["card"])


def _as_the_app_sends_it(card: dict, card_id: str) -> dict:
    return {"card_id": card_id, "workouts": [{
        "title": day["title"],
        "start_time": f"{day['date']}T{day['start_time']}:00",
        "end_time": f"{day['date']}T{day['end_time']}:00",
        "exercise_sets": [
            {"exercise_id": exercise["exercise_id"], "is_completed": False,
             **{k: v for k, v in one_set.items() if k in SET_FIELDS}}
            for exercise in day["exercises"] for one_set in exercise["sets"]
        ],
    } for day in card["data"]["days"]]}


def test_the_card_fits_the_plan_request(fake):
    body = _as_the_app_sends_it(_card(fake), str(uuid4()))
    fake.set(PLANS, {"card_id": body["card_id"], "replayed": False, "workouts": [],
                     "calendar": {"synced": 0, "failed": 0, "connected": False}})

    answer = backend_client.post(PLANS, json=body)

    assert answer["card_id"] == body["card_id"]
    assert 1 <= len(body["workouts"]) <= 14
    sets = [s for w in body["workouts"] for s in w["exercise_sets"]]
    assert len(sets) == 63 and not any(s["is_completed"] for s in sets)
    assert not any(was_done(w) for w in body["workouts"])


def test_the_snapshot_would_reject_more_than_14_workouts(fake):
    body = _as_the_app_sends_it(_card(fake), str(uuid4()))
    body["workouts"] = body["workouts"] * 3
    with pytest.raises(ContractViolation):
        backend_client.post(PLANS, json=body)
    fake.violations.clear()


def test_no_workout_tool_forwards_the_session_notes(fake):
    """Notes are free text that may hold health details: the tools answer field by field."""
    workout = {"id": "w-1", "title": "Push", "user_id": "u1", "notes": "SECRET knee pain",
               "start_time": "2026-06-01T18:00:00", "end_time": "2026-06-01T19:00:00", "exercise_sets": []}
    fake.set("/workouts", [workout])
    fake.set("/workouts/w-1", {**workout, "health_data": {"duration_ms": 1_800_000}})
    period = {"start_date": "2026-06-01", "end_date": "2026-06-30"}
    answers = [
        read_tools.get_workouts({"days": 3650}),
        read_tools.get_workouts_in_period(period),
        read_tools.get_workout_detail({"workout_id": "w-1"}),
        card_tools.show_workout_summary({"workout_id": "w-1"}),
    ]
    assert "SECRET" not in str(answers)
