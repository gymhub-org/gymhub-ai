"""Tests for the read tools migrated to the backend REST API.

Each tool must (1) hit the correct backend endpoint with the right params,
(2) adapt the response, (3) propagate the backend error envelope, and
(4) cope with empty data. The backend client is mocked, so these verify the
wiring and client-side logic without a running backend.
"""

from datetime import datetime, timedelta, timezone

from resolve_fixtures import RESOLVE, matched, unknown

import read_tools


def _recent(days_ago: int) -> str:
    return (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days_ago)).strftime("%Y-%m-%d")


# --------------------------------------------------------------------------
# get_analytics_summary
# --------------------------------------------------------------------------

def test_summary_calls_endpoint_with_days(fake):
    fake.set("/analytics/summary", {"workout_count": 5, "total_volume_kg": 440.0})
    out = read_tools.get_analytics_summary({"days": 30}, "u", None)
    assert fake.calls == [("GET", "/analytics/summary", {"days": 30})]
    assert out["workout_count"] == 5
    assert out["period_days"] == 30


def test_summary_default_days(fake):
    fake.set("/analytics/summary", {})
    read_tools.get_analytics_summary({}, "u", None)
    assert fake.params_for("/analytics/summary") == {"days": 30}


def test_summary_propagates_error(fake):
    fake.set("/analytics/summary", {"error": "backend HTTP 500"})
    out = read_tools.get_analytics_summary({"days": 7}, "u", None)
    assert out == {"error": "backend HTTP 500"}


# --------------------------------------------------------------------------
# get_muscle_balance
# --------------------------------------------------------------------------

def test_muscle_balance_totals(fake):
    fake.set("/analytics/muscle-balance", [
        {"week": "2026-W10", "muscle": "pecho", "volume": 100.0},
        {"week": "2026-W11", "muscle": "pecho", "volume": 50.0},
        {"week": "2026-W10", "muscle": "espalda", "volume": 30.0},
    ])
    out = read_tools.get_muscle_balance({"days": 90}, "u", None)
    assert fake.params_for("/analytics/muscle-balance") == {"days": 90}
    assert out["totals_by_muscle"] == {"pecho": 150.0, "espalda": 30.0}
    assert len(out["balance"]) == 3


def test_muscle_balance_empty(fake):
    fake.set("/analytics/muscle-balance", [])
    out = read_tools.get_muscle_balance({}, "u", None)
    assert out == {"balance": [], "totals_by_muscle": {}}


# --------------------------------------------------------------------------
# get_pending_cardio
# --------------------------------------------------------------------------

def test_pending_cardio_lists(fake):
    fake.set("/workouts/cardio-pending", [
        {"log_id": "1", "activity_name": "Run", "date": "2026-06-15 08:00", "duration_min": 30.0},
    ])
    out = read_tools.get_pending_cardio({}, "u", None)
    assert fake.calls_for("/workouts/cardio-pending")
    assert out["total"] == 1
    assert out["pending"][0]["activity_name"] == "Run"


def test_pending_cardio_empty(fake):
    fake.set("/workouts/cardio-pending", [])
    out = read_tools.get_pending_cardio({}, "u", None)
    assert out == {"pending": [], "total": 0}


def test_pending_cardio_propagates_error(fake):
    fake.set("/workouts/cardio-pending", {"error": "backend HTTP 500"})
    out = read_tools.get_pending_cardio({}, "u", None)
    assert out == {"error": "backend HTTP 500"}


# --------------------------------------------------------------------------
# get_exercise_frequency
# --------------------------------------------------------------------------

def _freq(exercise_name, muscle_name, count):
    # Shape of the backend ExerciseFrequency schema.
    return {"exercise_name": exercise_name, "muscle_name": muscle_name, "count": count}


def test_frequency_passthrough(fake):
    fake.set("/analytics/frequency", [_freq("Press Banca", "pecho", 4)])
    out = read_tools.get_exercise_frequency({"days": 90}, "u", None)
    assert out["exercises"] == [_freq("Press Banca", "pecho", 4)]


def test_frequency_muscle_filter(fake):
    fake.set("/analytics/frequency", [_freq("Press Banca", "pecho", 4), _freq("Remo", "espalda", 2)])
    out = read_tools.get_exercise_frequency({"muscle_name": "espalda"}, "u", None)
    assert out["exercises"] == [_freq("Remo", "espalda", 2)]


def test_frequency_muscle_filter_only_looks_at_the_muscle(fake):
    fake.set("/analytics/frequency", [_freq("Remo pecho apoyado", "espalda", 2), _freq("Press Banca", "Pecho", 4)])
    out = read_tools.get_exercise_frequency({"muscle_name": "pecho"}, "u", None)
    assert out["exercises"] == [_freq("Press Banca", "Pecho", 4)]


def test_frequency_error(fake):
    fake.set("/analytics/frequency", {"error": "x"})
    assert read_tools.get_exercise_frequency({}, "u", None) == {"error": "x"}


# --------------------------------------------------------------------------
# get_exercise_prs
# --------------------------------------------------------------------------

def _max_lift(exercise_name, muscle_name, max_value):
    # Shape of the backend MaxLift schema.
    return {"exercise_id": exercise_name.lower(), "exercise_name": exercise_name, "muscle_name": muscle_name,
            "max_value": max_value, "measurement": "kg", "date": "2026-06-01T10:00:00"}


def test_prs_all(fake):
    lifts = [_max_lift("Press Banca", "pecho", 60), _max_lift("Sentadilla", "pierna", 100)]
    fake.set("/analytics/max-lifts", lifts)
    out = read_tools.get_exercise_prs({}, "u", None)
    # The endpoint has no ``days`` parameter (it returns the last 60 days, all-time as fallback).
    assert fake.params_for("/analytics/max-lifts") is None
    assert out["prs"] == lifts


def test_prs_name_filter(fake):
    bench = _max_lift("Press Banca", "pecho", 60)
    fake.set(RESOLVE, matched({"id": "press banca", "name": "Press Banca", "muscle_id": "m1"}))
    fake.set("/analytics/max-lifts", [bench, _max_lift("Sentadilla", "pierna", 100)])
    out = read_tools.get_exercise_prs({"exercise_name": "Press Banca"}, "u", None)
    assert out["prs"] == [bench]


def test_prs_of_an_unknown_name_are_an_error_not_an_empty_list(fake):
    fake.set(RESOLVE, unknown())
    fake.set("/analytics/max-lifts", [_max_lift("Press Banca", "pecho", 60)])
    assert "error" in read_tools.get_exercise_prs({"exercise_name": "pierna"}, "u", None)


# --------------------------------------------------------------------------
# get_daily_health
# --------------------------------------------------------------------------

def test_daily_health_filters_and_averages(fake):
    fake.set("/health/daily", [
        {"date": _recent(2), "steps": 10000, "calories_out": 2000},
        {"date": _recent(1), "steps": 8000, "calories_out": 2200},
        {"date": _recent(40), "steps": 5000, "calories_out": 1000},  # outside 14-day cutoff
    ])
    out = read_tools.get_daily_health({"days": 14}, "u", None)
    assert len(out["data"]) == 2
    assert out["avg_steps"] == 9000
    assert out["avg_calories"] == 2100


def test_daily_health_empty(fake):
    fake.set("/health/daily", [])
    out = read_tools.get_daily_health({}, "u", None)
    assert out == {"data": [], "avg_steps": 0, "avg_calories": 0}


# --------------------------------------------------------------------------
# get_sleep_logs
# --------------------------------------------------------------------------

def test_sleep_logs_adaptation(fake):
    fake.set("/health/sleep", [
        {"id": "s-1", "user_id": "u", "health_log_id": "log-1",
         "date": _recent(1), "duration_ms": 7_200_000, "efficiency": 90, "minutes_deep": 60,
         "minutes_rem": 50, "minutes_light": 100, "minutes_wake": 10},
    ])
    out = read_tools.get_sleep_logs({"days": 14}, "u", None)
    assert out["logs"][0]["duration_h"] == 2.0
    assert out["logs"][0]["minutes_awake"] == 10
    assert out["avg_duration_h"] == 2.0
    assert out["avg_efficiency"] == 90


def test_sleep_logs_empty(fake):
    fake.set("/health/sleep", [])
    out = read_tools.get_sleep_logs({}, "u", None)
    assert out["logs"] == [] and out["avg_efficiency"] == 0


# --------------------------------------------------------------------------
# get_weight_logs
# --------------------------------------------------------------------------

def test_weight_logs_cutoff_and_latest(fake):
    fake.set("/weight/", [
        {"date": _recent(100), "weight_kg": 90.0, "body_fat_pct": 22.0},  # outside 90-day cutoff
        {"date": _recent(10), "weight_kg": 88.0, "body_fat_pct": 21.0},
        {"date": _recent(2), "weight_kg": 87.5, "body_fat_pct": 20.5},
    ])
    out = read_tools.get_weight_logs({"days": 90}, "u", None)
    assert len(out["logs"]) == 2
    assert out["latest_weight_kg"] == 87.5
    assert out["latest_body_fat_pct"] == 20.5


def test_weight_logs_empty(fake):
    fake.set("/weight/", [])
    out = read_tools.get_weight_logs({}, "u", None)
    assert out["latest_weight_kg"] is None


# --------------------------------------------------------------------------
# get_user_profile  (combines /auth/me + /weight)
# --------------------------------------------------------------------------

def test_user_profile_combines_sources(fake):
    fake.set("/auth/me", {"name": "IvÃ¡n", "height_cm": 188})
    fake.set("/weight/", [
        {"date": "2026-06-01", "weight_kg": 89.0, "body_fat_pct": 22.0},
        {"date": "2026-06-10", "weight_kg": 88.0, "body_fat_pct": 21.0},
    ])
    out = read_tools.get_user_profile({}, "u", None)
    assert out["name"] == "IvÃ¡n"
    assert out["height_cm"] == 188
    assert out["weight_kg"] == 88.0
    assert out["weight_date"] == "2026-06-10"


def test_user_profile_no_weight(fake):
    fake.set("/auth/me", {"name": "IvÃ¡n", "height_cm": 188})
    fake.set("/weight/", [])
    out = read_tools.get_user_profile({}, "u", None)
    assert out["weight_kg"] is None


def test_user_profile_error(fake):
    fake.set("/auth/me", {"error": "backend HTTP 401"})
    out = read_tools.get_user_profile({}, "u", None)
    assert out == {"error": "backend HTTP 401"}
