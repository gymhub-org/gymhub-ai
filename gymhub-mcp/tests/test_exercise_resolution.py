"""Exercise names reach the backend as-is: ``GET /exercises/resolve`` decides what they mean.

The tools never match names themselves. An ambiguous name is handed back to the model with
its candidates and nothing is written; an unknown one says so. A guess is never written.
"""

import pytest
from resolve_fixtures import RESOLVE, ambiguous, entry, matched, resolve_calls, unknown

import read_tools
import write_tools

BENCH = entry("ex-1", "Press Banca", display_name="Bench Press")
CURL_A = entry("ex-2", "Curl Biceps", display_name="Curl de bíceps", muscle="biceps")
CURL_B = entry("ex-3", "Curl Martillo", display_name="Curl martillo", muscle="biceps")

WORKOUT = {
    "title": "Pecho", "start_time": "2026-06-21T18:00:00", "end_time": "2026-06-21T19:00:00",
    "exercises": [{"exercise_name": "Press Banca", "sets": [{"value": "80", "measurement": "kg"}]}],
}


def _writes(fake):
    return [c for c in fake.calls if c[0] in ("POST", "PUT")]


def _create(name="Press Banca"):
    return write_tools.create_workout({**WORKOUT, "exercises": [{"exercise_name": name, "sets": [{"value": "80"}]}]}, "t")


def _add_set(fake, name="Press Banca"):
    fake.set("/workouts/w-1", {"id": "w-1", "title": "Pecho", "start_time": "2026-06-21T18:00:00",
                               "end_time": "2026-06-21T19:00:00", "exercise_sets": []})
    return write_tools.add_set_to_workout({"workout_id": "w-1", "exercise_name": name, "value": "80"}, "t")


# --- every tool that takes a name resolves it through the backend --------------------------

@pytest.mark.parametrize("call", [
    lambda fake, n: read_tools.get_exercise_history({"exercise_name": n}, "u", None),
    lambda fake, n: read_tools.get_weight_progress({"exercise_name": n}, "u", None),
    lambda fake, n: read_tools.predict_performance_trend({"exercise_name": n}, "u", None),
    lambda fake, n: read_tools.get_exercise_media({"exercise_name": n}, "u", None),
    lambda fake, n: read_tools.get_exercise_prs({"exercise_name": n}, "u", None),
    lambda fake, n: _create(n),
    lambda fake, n: _add_set(fake, n),
], ids=["history", "weight_progress", "trend", "media", "prs", "create_workout", "add_set"])
class TestEveryNameTool:
    def test_exact_spanish_name_is_sent_to_the_backend_untouched(self, fake, call):
        fake.set(RESOLVE, matched(BENCH))
        call(fake, "Press Banca")
        assert resolve_calls(fake) == ["Press Banca"]

    def test_exact_english_name_is_sent_to_the_backend_untouched(self, fake, call):
        fake.set(RESOLVE, matched(BENCH))
        call(fake, "Bench Press")
        assert resolve_calls(fake) == ["Bench Press"]

    def test_the_catalog_is_never_listed_to_match_a_name_locally(self, fake, call):
        fake.set(RESOLVE, matched(BENCH))
        call(fake, "Press Banca")
        assert fake.calls_for("/exercises") == []

    def test_ambiguous_name_returns_the_candidates_and_writes_nothing(self, fake, call):
        fake.set(RESOLVE, ambiguous(CURL_A, CURL_B))
        out = call(fake, "curl")
        assert out["status"] == "ambiguous"
        assert [c["name"] for c in out["candidates"]] == ["Curl de bíceps", "Curl martillo"]
        assert "curl" in out["error"]
        assert _writes(fake) == []
        assert [p for _, p, _ in fake.calls if p.startswith("/analytics")] == []

    def test_unknown_name_says_so_and_writes_nothing(self, fake, call):
        fake.set(RESOLVE, unknown())
        out = call(fake, "Zancada fantasma")
        assert out["status"] == "unknown"
        assert "Zancada fantasma" in out["error"]
        assert "list_exercises" in out["error"]
        assert _writes(fake) == []

    def test_a_backend_error_is_passed_on_and_writes_nothing(self, fake, call):
        fake.set(RESOLVE, {"error": "backend HTTP 500"})
        out = call(fake, "Press Banca")
        assert out == {"error": "backend HTTP 500"}
        assert _writes(fake) == []

    def test_a_blank_name_never_reaches_the_backend(self, fake, call):
        out = call(fake, "   ")
        assert "error" in out
        assert fake.calls_for(RESOLVE) == []

    def test_a_name_longer_than_the_backend_accepts_never_reaches_it(self, fake, call):
        out = call(fake, "x" * 201)
        assert "error" in out
        assert fake.calls_for(RESOLVE) == []


# --- what each tool does with a match -----------------------------------------------------

def test_history_uses_the_matched_id_and_reports_the_name_in_the_user_language(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/analytics/exercise-history/ex-1", [])
    out = read_tools.get_exercise_history({"exercise_name": "Bench Press"}, "u", None)
    assert out == {"exercise": "Bench Press", "metric": None, "unit": None, "history": []}


def test_the_stored_name_is_reported_when_there_is_no_display_name(fake):
    fake.set(RESOLVE, matched(entry("ex-1", "Press Banca")))
    fake.set("/analytics/exercise-history/ex-1", [])
    assert read_tools.get_exercise_history({"exercise_name": "Press Banca"}, "u", None)["exercise"] == "Press Banca"


def test_create_workout_writes_the_set_of_the_matched_exercise(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/workouts", {"id": "w-new", "title": "Pecho", "exercise_sets": []})
    out = _create("Bench Press")
    assert out["success"] is True
    body = fake.calls_for("/workouts", "POST")[0][2]
    assert [s["exercise_id"] for s in body["exercise_sets"]] == ["ex-1"]


def test_create_workout_writes_nothing_when_a_later_exercise_is_ambiguous(fake):
    fake.set_queue(RESOLVE, [matched(BENCH), ambiguous(CURL_A, CURL_B)])
    out = write_tools.create_workout({**WORKOUT, "exercises": [
        {"exercise_name": "Bench Press", "sets": [{"value": "80"}]},
        {"exercise_name": "curl", "sets": [{"value": "20"}]},
    ]}, "t")
    assert out["status"] == "ambiguous"
    assert _writes(fake) == []


def test_add_set_appends_the_set_of_the_matched_exercise_and_names_it(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set_queue("/workouts/w-1", [
        {"id": "w-1", "title": "Pecho", "start_time": "2026-06-21T18:00:00", "end_time": "2026-06-21T19:00:00",
         "exercise_sets": []},
        {"id": "w-1", "title": "Pecho", "exercise_sets": []},
    ])
    out = write_tools.add_set_to_workout({"workout_id": "w-1", "exercise_name": "Bench Press", "value": "80"}, "t")
    assert out["exercise"] == "Bench Press"
    assert fake.calls_for("/workouts/w-1", "PUT")[0][2]["exercise_sets"][0]["exercise_id"] == "ex-1"


def test_prs_of_an_exercise_are_picked_by_id_not_by_text(fake):
    bench = {"exercise_id": "ex-1", "exercise_name": "Press Banca", "muscle_name": "pecho",
             "max_value": 60.0, "measurement": "kg", "date": "2026-06-01T10:00:00"}
    other = {**bench, "exercise_id": "ex-9", "exercise_name": "Press Banca Inclinado"}
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/analytics/max-lifts", [bench, other])
    assert read_tools.get_exercise_prs({"exercise_name": "Bench Press"}, "u", None) == {"prs": [bench]}


def test_prs_without_a_name_resolve_nothing(fake):
    fake.set("/analytics/max-lifts", [])
    assert read_tools.get_exercise_prs({}, "u", None) == {"prs": []}
    assert fake.calls_for(RESOLVE) == []


# --- request_exercise: only a name that is certainly new becomes a request ------------------

def _request(fake, name="Aperturas"):
    fake.set("/muscles", [{"id": "m1", "name": "pecho"}])
    fake.set("/exercise-requests", {"id": "r1", "status": "pending"})
    return write_tools.request_exercise({"exercise_name": name, "muscle_name": "pecho"}, "t")


def test_request_exercise_refuses_a_name_the_catalog_already_has_in_any_language(fake):
    fake.set(RESOLVE, matched(BENCH))
    out = _request(fake, "Bench Press")
    assert out["ok"] is False and "Bench Press" in out["error"]
    assert fake.calls_for("/exercise-requests", "POST") == []


def test_request_exercise_asks_to_pick_when_the_name_is_ambiguous(fake):
    fake.set(RESOLVE, ambiguous(CURL_A, CURL_B))
    out = _request(fake, "curl")
    assert out["ok"] is False and out["status"] == "ambiguous"
    assert len(out["candidates"]) == 2
    assert fake.calls_for("/exercise-requests", "POST") == []


def test_request_exercise_is_created_for_an_unknown_name(fake):
    fake.set(RESOLVE, unknown())
    assert _request(fake)["ok"] is True
    assert resolve_calls(fake) == ["Aperturas"]


def test_request_exercise_does_not_create_a_request_when_the_catalog_cannot_be_checked(fake):
    fake.set(RESOLVE, {"error": "backend HTTP 500"})
    out = _request(fake)
    assert out["ok"] is False
    assert fake.calls_for("/exercise-requests", "POST") == []


def test_a_match_carries_the_tracking_type_of_the_exercise():
    from unittest import mock

    import backend_client
    import exercise_resolution

    answer = matched({**entry("ex-1", "Plancha"), "tracking_type": "duration"})
    with mock.patch.object(backend_client, "get", return_value=answer):
        assert exercise_resolution.resolve_exercise("Plancha")["exercise"] == {
            "id": "ex-1", "name": "Plancha", "tracking_type": "duration"}
