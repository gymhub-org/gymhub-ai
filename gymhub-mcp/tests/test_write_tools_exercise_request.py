"""Tests for the request_exercise write tool."""

from resolve_fixtures import RESOLVE, matched, unknown

import write_tools

MUSCLES = [{"id": "m1", "name": "pecho"}, {"id": "m2", "name": "espalda"}]
EXERCISES = [{"id": "e1", "name": "Press Banca", "muscle_id": "m1", "muscle": MUSCLES[0]}]


def _backend(fake, created=None, resolution=None):
    fake.set("/muscles", MUSCLES)
    fake.set(RESOLVE, resolution or unknown())
    fake.set("/exercise-requests", created or {"id": "r1", "status": "pending"})


def test_existing_muscle_creates_exercise_request(fake):
    _backend(fake)
    out = write_tools.request_exercise({"exercise_name": " Aperturas ", "muscle_name": "PECHO"}, "t")
    assert out == {"ok": True, "request_id": "r1", "status": "pending", "exercise_name": "Aperturas", "muscle": "pecho"}
    assert fake.calls_for("/exercise-requests", "POST")[0][2] == {
        "type": "exercise", "exercise_name": "Aperturas", "muscle_id": "m1",
    }


def test_unknown_muscle_requests_muscle_with_exercise(fake):
    _backend(fake)
    out = write_tools.request_exercise({"exercise_name": "Hip Thrust", "muscle_name": "Glúteo"}, "t")
    assert out["ok"] is True
    assert fake.calls_for("/exercise-requests", "POST")[0][2] == {
        "type": "muscle_with_exercise", "exercise_name": "Hip Thrust", "muscle_name": "Glúteo",
    }


def test_refuses_when_exercise_already_exists(fake):
    _backend(fake, resolution=matched(EXERCISES[0]))
    out = write_tools.request_exercise({"exercise_name": "press banca", "muscle_name": "pecho"}, "t")
    assert out["ok"] is False
    assert "Press Banca" in out["error"]
    assert fake.calls_for("/exercise-requests", "POST") == []


def test_validates_required_fields_and_length(fake):
    _backend(fake)
    assert write_tools.request_exercise({"exercise_name": "", "muscle_name": "pecho"}, "t")["ok"] is False
    assert write_tools.request_exercise({"exercise_name": "X", "muscle_name": " "}, "t")["ok"] is False
    assert write_tools.request_exercise({"exercise_name": "x" * 101, "muscle_name": "pecho"}, "t")["ok"] is False
    assert fake.calls_for("/exercise-requests", "POST") == []


def test_backend_error_is_returned(fake):
    _backend(fake, created={"error": "backend HTTP 400"})
    assert write_tools.request_exercise({"exercise_name": "Nuevo", "muscle_name": "pecho"}, "t") == {
        "error": "backend HTTP 400"
    }
