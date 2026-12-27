"""Tests for the training analytics, workout detail and exercise catalog read tools."""

from resolve_fixtures import RESOLVE, matched, unknown

import read_tools


def _exercise(id_="ex-1", name="Press Banca", muscle_id="m1", muscle_name="pecho", tracking_type="weight_reps"):
    return {"id": id_, "name": name, "tracking_type": tracking_type, "muscle_id": muscle_id, "muscle": {"id": muscle_id, "name": muscle_name}}


# ---------------------------------------------------------------------------
# get_workout_frequency
# ---------------------------------------------------------------------------

def test_workout_frequency_returns_weeks_and_totals(fake):
    fake.set("/analytics/workout-frequency", [
        {"week": "2026-W10", "count": 3},
        {"week": "2026-W11", "count": 0},
        {"week": "2026-W12", "count": 4},
    ])
    out = read_tools.get_workout_frequency({"days": 21})
    assert out["weeks"][0] == {"week": "2026-W10", "count": 3}
    assert out["total_workouts"] == 7
    assert out["avg_per_week"] == 2.3
    assert out["period_days"] == 21
    assert fake.params_for("/analytics/workout-frequency") == {"days": 21}


def test_workout_frequency_empty_has_zero_average(fake):
    fake.set("/analytics/workout-frequency", [])
    out = read_tools.get_workout_frequency({})
    assert out["total_workouts"] == 0
    assert out["avg_per_week"] == 0.0


def test_workout_frequency_propagates_backend_error(fake):
    fake.set("/analytics/workout-frequency", {"error": "backend HTTP 500"})
    assert read_tools.get_workout_frequency({}) == {"error": "backend HTTP 500"}


def test_days_are_clamped_to_a_sane_range(fake):
    fake.set("/analytics/workout-frequency", [])
    read_tools.get_workout_frequency({"days": 999999})
    read_tools.get_workout_frequency({"days": -5})
    sent = [c[2]["days"] for c in fake.calls_for("/analytics/workout-frequency")]
    assert sent == [3650, 1]


# ---------------------------------------------------------------------------
# get_volume_trend
# ---------------------------------------------------------------------------

def test_volume_trend_formats_dates_and_summarises(fake):
    fake.set("/analytics/volume-trend", [
        {"date": "2026-03-01T00:00:00", "volume": 1000.0, "volume_kind": "load"},
        {"date": "2026-03-04T00:00:00", "volume": 1500.5, "volume_kind": "load"},
    ])
    out = read_tools.get_volume_trend({"days": 30})
    assert out["sessions"] == [
        {"date": "2026-03-01", "volume": 1000.0, "volume_kind": "load"},
        {"date": "2026-03-04", "volume": 1500.5, "volume_kind": "load"},
    ]
    assert out["total_volume"] == 2500.5
    assert out["max_session"] == {"date": "2026-03-04", "volume": 1500.5, "volume_kind": "load"}
    assert out["unit"] == "kg"


def test_volume_trend_empty(fake):
    fake.set("/analytics/volume-trend", [])
    out = read_tools.get_volume_trend({})
    assert out["sessions"] == []
    assert out["max_session"] is None


# ---------------------------------------------------------------------------
# get_session_durations
# ---------------------------------------------------------------------------

def test_session_durations_average_min_max(fake):
    fake.set("/analytics/session-durations", [
        {"date": "2026-03-01T18:00:00", "duration_min": 60.0},
        {"date": "2026-03-03T18:00:00", "duration_min": 90.0},
    ])
    out = read_tools.get_session_durations({"days": 30})
    assert out["sessions"][0] == {"date": "2026-03-01", "duration_min": 60.0}
    assert out["avg_min"] == 75.0
    assert out["min_min"] == 60.0
    assert out["max_min"] == 90.0


def test_session_durations_empty(fake):
    fake.set("/analytics/session-durations", [])
    out = read_tools.get_session_durations({})
    assert out["sessions"] == []
    assert out["avg_min"] is None


# ---------------------------------------------------------------------------
# get_workout_detail
# ---------------------------------------------------------------------------

def test_workout_detail_groups_sets_and_includes_health(fake):
    fake.set("/workouts/w-1", {
        "id": "w-1", "title": "Pecho", "start_time": "2026-03-01T18:00:00", "end_time": "2026-03-01T19:00:00",
        "exercise_sets": [
            {"value": "80", "measurement": "kg", "is_completed": True,
             "exercise": {"name": "Press Banca"}},
            {"value": "75", "measurement": "kg", "is_completed": False,
             "exercise": {"name": "Press Banca"}},
        ],
        "health_data": {
            "id": "hd-1", "workout_id": "w-1", "health_log_id": "log-1",
            "calories": 400, "heart_rate_avg": 120, "duration_ms": 3_600_000,
            "distance_km": 0.0, "elevation_gain_m": 0.0, "activity_name": "Weights",
            "azm_fat_burn": 0, "azm_cardio": 0, "azm_peak": 0, "has_gps": False,
        },
    })
    out = read_tools.get_workout_detail({"workout_id": "w-1"})
    assert out["id"] == "w-1"
    assert out["duration_min"] == 60.0
    assert out["exercises"]["Press Banca"] == ["80 kg", "75 kg"]
    assert out["health"]["calories"] == 400


def test_workout_detail_without_health_data_has_no_health_block(fake):
    fake.set("/workouts/w-1", {
        "id": "w-1", "title": "Pecho", "start_time": "2026-03-01T18:00:00",
        "end_time": "2026-03-01T19:00:00", "exercise_sets": [], "health_data": None,
    })
    out = read_tools.get_workout_detail({"workout_id": "w-1"})
    assert out["health"] is None


def test_workout_detail_requires_id(fake):
    assert "error" in read_tools.get_workout_detail({"workout_id": "  "})
    assert fake.calls == []


def test_workout_detail_escapes_path_segment(fake):
    fake.set("/workouts/..%2Fweight", {"error": "backend HTTP 404"})
    out = read_tools.get_workout_detail({"workout_id": "../weight"})
    assert "error" in out
    assert fake.last_path() == "/workouts/..%2Fweight"


def test_workout_detail_not_found_is_error(fake):
    fake.set("/workouts/nope", {"error": "backend HTTP 404", "detail": "Workout not found"})
    assert "error" in read_tools.get_workout_detail({"workout_id": "nope"})


# ---------------------------------------------------------------------------
# list_muscles / list_exercises
# ---------------------------------------------------------------------------

def test_list_muscles(fake):
    fake.set("/muscles", [{"id": "m1", "name": "pecho"}, {"id": "m2", "name": "espalda"}])
    out = read_tools.list_muscles({})
    assert out == {"muscles": ["pecho", "espalda"]}


def test_list_exercises_all_grouped_by_muscle(fake):
    fake.set("/exercises", [
        _exercise("e1", "Press Banca", "m1", "pecho"),
        _exercise("e2", "Aperturas", "m1", "pecho"),
        _exercise("e4", "Fondos", "m1", "pecho", tracking_type="reps"),
        _exercise("e3", "Remo", "m2", "espalda"),
    ])
    out = read_tools.list_exercises({})
    assert out["by_muscle"] == {
        "pecho": {"weight_reps": ["Press Banca", "Aperturas"], "reps": ["Fondos"]},
        "espalda": {"weight_reps": ["Remo"]},
    }
    assert out["total"] == 4


def test_list_exercises_filters_by_muscle_partial_case_insensitive(fake):
    fake.set("/exercises", [
        _exercise("e1", "Press Banca", "m1", "pecho"),
        _exercise("e3", "Remo", "m2", "espalda"),
    ])
    out = read_tools.list_exercises({"muscle_name": "ESP"})
    assert out["by_muscle"] == {"espalda": {"weight_reps": ["Remo"]}}
    assert out["total"] == 1


def test_list_exercises_handles_missing_muscle(fake):
    fake.set("/exercises", [{"id": "e9", "name": "Raro", "muscle_id": "x", "muscle": None}])
    out = read_tools.list_exercises({})
    assert out["by_muscle"] == {"sin músculo": {"unknown": ["Raro"]}}


# ---------------------------------------------------------------------------
# get_exercise_media
# ---------------------------------------------------------------------------

def test_exercise_media_resolves_name_then_fetches(fake):
    fake.set(RESOLVE, matched(_exercise("e1", "Press Banca")))
    fake.set("/exercises/e1/media", {"video_url_1": "https://y/1", "video_url_2": None, "image_url": "https://i/1"})
    out = read_tools.get_exercise_media({"exercise_name": "Press Banca"})
    assert out == {
        "exercise": "Press Banca",
        "videos": ["https://y/1"],
        "image_url": "https://i/1",
    }


def test_exercise_media_unknown_exercise(fake):
    fake.set(RESOLVE, unknown())
    out = read_tools.get_exercise_media({"exercise_name": "zzz"})
    assert "error" in out


# ---------------------------------------------------------------------------
# get_my_exercise_requests
# ---------------------------------------------------------------------------

def test_my_exercise_requests_trims_to_relevant_fields(fake):
    fake.set("/exercise-requests/my", [{
        "id": "r1", "type": "exercise", "exercise_name": "Hip Thrust", "muscle_id": "m3",
        "muscle_name": None, "status": "pending", "rejection_reason": None, "exercise_id": None,
        "created_at": "2026-03-01T10:00:00", "reviewed_at": None,
        "requested_by": {"id": "u", "name": "Ana", "email": "ana@example.com"},
        "muscle": {"id": "m3", "name": "glúteo"},
    }])
    out = read_tools.get_my_exercise_requests({})
    assert out["requests"] == [{
        "id": "r1", "exercise_name": "Hip Thrust", "muscle": "glúteo", "status": "pending",
        "rejection_reason": None, "created_at": "2026-03-01",
    }]
    assert "email" not in str(out)
