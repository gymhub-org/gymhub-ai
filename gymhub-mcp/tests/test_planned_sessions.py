"""A session that was only planned is never presented or counted as one the user did."""

from datetime import datetime, timedelta, timezone

import pytest

import card_tools
import read_tools

BENCH = {"id": "ex-1", "name": "Press Banca", "muscle_id": "m1", "muscle": {"id": "m1", "name": "pecho"}}


def _when(days_ago: int) -> str:
    moment = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days_ago)
    return moment.isoformat(timespec="seconds")


def _workout(title: str, days_ago: int, done: bool, weight: float = 80.0) -> dict:
    start = _when(days_ago)
    return {
        "id": title, "title": title, "user_id": "u1", "start_time": start, "end_time": start,
        "exercise_sets": [{
            "id": f"s-{title}", "exercise_id": "ex-1", "is_completed": done, "value": str(weight),
            "measurement": "kg", "set_number": 1, "reps": 8, "weight_kg": weight, "duration_s": None,
            "distance_m": None, "exercise": BENCH,
        }],
    }


DONE = _workout("done", 2, True)
MISSED = _workout("missed", 1, False)
NEXT = _workout("next", -3, False)
PERIOD = {"start_date": "2026-01-01", "end_date": "2030-12-31"}


def _statuses(workouts):
    return {w["title"]: w["status"] for w in workouts}


@pytest.mark.parametrize("read", [
    lambda: read_tools.get_workouts({})["workouts"],
    lambda: read_tools.get_workouts_in_period(PERIOD),
], ids=["get_workouts", "get_workouts_in_period"])
def test_lists_mark_each_session_as_done_or_planned(fake, read):
    fake.set("/workouts", [NEXT, MISSED, DONE])
    assert _statuses(read()) == {"next": "planned", "missed": "planned", "done": "done"}


def test_planned_sessions_do_not_use_up_the_limit_of_done_ones(fake):
    fake.set("/workouts", [_workout(f"plan {n}", -n, False) for n in range(5, 0, -1)] + [DONE])
    out = read_tools.get_workouts({"limit": 2})["workouts"]
    assert [w["title"] for w in out] == ["plan 5", "plan 4", "done"]


def test_the_detail_of_a_workout_says_whether_it_was_done(fake):
    fake.set("/workouts/missed", MISSED)
    assert read_tools.get_workout_detail({"workout_id": "missed"})["status"] == "planned"


def test_the_count_of_a_period_separates_done_from_planned(fake):
    fake.set("/workouts", [NEXT, MISSED, DONE])
    out = read_tools.get_workout_count_in_period(PERIOD)
    assert (out["count"], out["planned_count"]) == (1, 2)


def test_a_planned_session_has_no_summary_card(fake):
    fake.set("/workouts/missed", MISSED)
    out = card_tools.show_workout_summary({"workout_id": "missed"})
    assert "error" in out and "card" not in out


def test_recovery_looks_only_at_done_sessions(fake):
    fake.set("/workouts", [NEXT, MISSED, DONE])
    with_planned = read_tools.suggest_recovery_protocol({})
    fake.set("/workouts", [DONE])
    assert with_planned == read_tools.suggest_recovery_protocol({})


def test_overtraining_counts_only_done_sessions(fake):
    fake.set_queue("/workouts", [[NEXT, MISSED, DONE], []])
    with_planned = read_tools.get_overtraining_risk_assessment({})
    fake.set_queue("/workouts", [[DONE], []])
    assert with_planned == read_tools.get_overtraining_risk_assessment({})


def test_correlation_uses_the_volume_of_done_sessions_only(fake):
    logs = [{"date": _when(n)[:10], "weight_kg": 80.0 + n} for n in (1, 2, 3, 4)]
    done = [_workout(f"d{n}", n, True, weight=50.0 + n) for n in (2, 3, 4)]
    args = {"metric1": "workout_volume", "metric2": "weight"}
    fake.set("/weight/", logs)
    fake.set("/workouts", [_workout("missed", 1, False, weight=500.0)] + done)
    with_planned = read_tools.analyze_performance_correlation(args)
    fake.set("/workouts", done)
    assert with_planned == read_tools.analyze_performance_correlation(args)
