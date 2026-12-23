"""sync_health_to_workout against the real shape of POST /workouts/{id}/sync-health."""

import write_tools

# POST /workouts/{id}/sync-health returns the FitbitData schema itself (flat),
# not a workout wrapping it in "fitbit_data".
SYNC_HEALTH_RESPONSE = {
    "id": "fd-1",
    "workout_id": "w-1",
    "fitbit_log_id": "log-9",
    "calories": 420,
    "heart_rate_avg": 131,
    "duration_ms": 3_600_000,
    "distance_km": 0.0,
    "elevation_gain_m": 0.0,
    "activity_name": "Weights",
    "azm_fat_burn": 10,
    "azm_cardio": 5,
    "azm_peak": 1,
    "has_gps": False,
}


def test_sync_reads_flat_backend_response(fake):
    fake.set("/workouts/w-1/sync-health", SYNC_HEALTH_RESPONSE)
    out = write_tools.sync_health_to_workout({"workout_id": "w-1"}, "tok")
    assert out == {
        "success": True,
        "calories": 420,
        "heart_rate_avg": 131,
        "duration_min": 60.0,
    }
    assert fake.calls == [("POST", "/workouts/w-1/sync-health", None)]


def test_sync_without_duration_returns_none_duration(fake):
    fake.set("/workouts/w-1/sync-health", {**SYNC_HEALTH_RESPONSE, "duration_ms": 0})
    out = write_tools.sync_health_to_workout({"workout_id": "w-1"}, "tok")
    assert out["duration_min"] is None


def test_sync_backend_error_is_returned(fake):
    fake.set("/workouts/w-1/sync-health", {"error": "backend HTTP 404"})
    out = write_tools.sync_health_to_workout({"workout_id": "w-1"}, "tok")
    assert out == {"error": "backend HTTP 404"}
