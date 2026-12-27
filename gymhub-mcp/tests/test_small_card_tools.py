"""show_pr, show_workout_summary and suggest_replies: read-only card tools (spec 5.2)."""

import pytest
from card_schema import validate
from resolve_fixtures import RESOLVE, ambiguous, matched

import card_tools

BENCH_ID = "11111111-1111-4111-8111-111111111111"
WORKOUT_ID = "22222222-2222-4222-8222-222222222222"
BENCH = {"id": BENCH_ID, "name": "Press Banca", "slug": "press-banca", "muscle_id": "m1",
         "muscle": {"id": "m1", "name": "pecho"}, "tracking_type": "weight_reps"}
LIFT = {"exercise_id": BENCH_ID, "exercise_name": "Press Banca", "muscle_name": "pecho",
        "max_value": 85.0, "measurement": "kg", "metric": "weight_kg", "date": "2026-06-01T18:00:00"}


def _set(number, **fields):
    base = {"id": f"s{number}", "exercise_id": BENCH_ID, "is_completed": True, "value": "", "measurement": "",
            "set_number": number, "reps": None, "weight_kg": None, "duration_s": None, "distance_m": None,
            "exercise": {k: v for k, v in BENCH.items() if k != "slug"}}
    return {**base, **fields}


WORKOUT = {
    "id": WORKOUT_ID, "title": "Push", "user_id": "u1",
    "start_time": "2026-06-01T18:00:00", "end_time": "2026-06-01T19:00:00",
    "exercise_sets": [_set(1, reps=8, weight_kg=80.0), _set(2, reps=5, weight_kg=85.0)],
}


def _no_writes(fake):
    return [method for method, _, _ in fake.calls if method != "GET"] == []


def test_show_pr_is_the_record_of_that_exercise(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/analytics/max-lifts", [LIFT])
    out = card_tools.show_pr({"exercise_name": "press banca"})

    assert validate(out["card"])["data"] == {
        "exercise_id": BENCH_ID, "name": "Press Banca", "metric": "weight_kg", "value": 85.0,
        "unit": "kg", "achieved_at": "2026-06-01",
    }
    assert "85 kg" in out["summary"] and _no_writes(fake)


@pytest.mark.parametrize("resolution, lifts", [(ambiguous(), [LIFT]), (matched(BENCH), [])],
                         ids=["ambiguous", "no-record"])
def test_show_pr_without_a_certain_record_gives_no_card(fake, resolution, lifts):
    fake.set(RESOLVE, resolution)
    fake.set("/analytics/max-lifts", lifts)
    out = card_tools.show_pr({"exercise_name": "press"})
    assert "error" in out and "card" not in out


def test_a_workout_summary_lists_sets_marks_records_and_totals_the_volume(fake):
    fake.set(f"/workouts/{WORKOUT_ID}", WORKOUT)
    fake.set("/analytics/max-lifts", [LIFT])
    out = card_tools.show_workout_summary({"workout_id": WORKOUT_ID})

    assert validate(out["card"])["data"] == {
        "workout_id": WORKOUT_ID, "title": "Push", "date": "2026-06-01", "duration_min": 60,
        "exercises": [{"name": "Press Banca", "sets_text": "8 reps, 80 kg; 5 reps, 85 kg", "is_pr": True}],
        "volume_kg": 1065.0,
    }
    assert "Push" in out["summary"] and _no_writes(fake)


def test_the_summary_carries_no_health_data(fake):
    """The duration comes from the clock of the workout, not from the health provider."""
    fake.set(f"/workouts/{WORKOUT_ID}", {**WORKOUT, "health_data": {"duration_ms": 1_800_000, "calories": 500}})
    out = card_tools.show_workout_summary({"workout_id": WORKOUT_ID})
    assert out["card"]["data"]["duration_min"] == 60
    assert "500" not in str(out)


def test_the_last_workout_is_the_newest_one_done_not_a_missed_plan(fake):
    missed = {**WORKOUT, "id": "33333333-3333-4333-8333-333333333333", "title": "Missed",
              "exercise_sets": [_set(1, reps=8, weight_kg=80.0, is_completed=False)]}
    fake.set("/workouts", [missed, WORKOUT])
    out = card_tools.show_workout_summary({"last": True})

    assert out["card"]["data"]["workout_id"] == WORKOUT_ID
    assert "end_date" in fake.params_for("/workouts")


def test_the_last_workout_is_never_a_missed_plan(fake):
    fake.set("/workouts", [{**WORKOUT, "exercise_sets": [_set(1, reps=8, weight_kg=80.0, is_completed=False)]}])
    out = card_tools.show_workout_summary({"last": True})
    assert "error" in out and "card" not in out


def test_an_old_unticked_workout_is_still_the_last_one(fake):
    old = {**WORKOUT, "exercise_sets": [_set(1, weight_kg=80.0, value="80", measurement="kg", is_completed=False)]}
    fake.set("/workouts", [old])
    assert card_tools.show_workout_summary({"last": True})["card"]["data"]["workout_id"] == WORKOUT_ID


@pytest.mark.parametrize("args", [{}, {"last": True}], ids=["no-id", "no-workouts"])
def test_a_summary_without_a_workout_is_an_error(fake, args):
    out = card_tools.show_workout_summary(args)
    assert "error" in out and "card" not in out


def test_quick_replies_are_plain_short_chips(fake):
    out = card_tools.suggest_replies({"items": [{"label": "Plan my week", "message": "Plan my week, please"}]})
    assert validate(out["card"])["data"]["items"] == [{"label": "Plan my week", "message": "Plan my week, please"}]
    assert fake.calls == []


@pytest.mark.parametrize("items", [
    [], [{"label": "a", "message": "b"}] * 5, [{"label": "x" * 41, "message": "b"}],
    [{"label": "a", "message": "x" * 201}], [{"label": " ", "message": "b"}],
    [{"label": "a", "message": "see https://x.io"}], "no",
], ids=["none", "five", "long-label", "long-message", "blank", "url", "not-a-list"])
def test_bad_quick_replies_give_no_card(fake, items):
    out = card_tools.suggest_replies({"items": items})
    assert "error" in out and "card" not in out
