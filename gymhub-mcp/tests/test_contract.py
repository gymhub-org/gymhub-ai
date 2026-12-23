"""The backend contract (OpenAPI snapshot) and the strictness of ``FakeBackend``.

A test double must not be more permissive than what it replaces. Each test below feeds the
fake something the real backend could never send or accept and expects a loud failure.
"""

import pytest

import read_tools
import write_tools
from contract_support import CONTRACT, UNTYPED_RESPONSES, ContractViolation, is_error_envelope

# --------------------------------------------------------------------------
# The snapshot
# --------------------------------------------------------------------------


def test_the_snapshot_records_the_backend_commit_it_came_from():
    assert len(CONTRACT.backend_commit) == 40


def test_the_snapshot_has_the_routes_the_tools_need():
    assert len(CONTRACT.operations) >= 60
    for method, path in [("GET", "/workouts"), ("POST", "/weight/"), ("GET", "/analytics/max-lifts")]:
        assert CONTRACT.find(method, path), (method, path)


def test_a_literal_segment_wins_over_a_path_parameter():
    assert CONTRACT.find("GET", "/workouts/cardio-pending").template == "/workouts/cardio-pending"
    assert CONTRACT.find("GET", "/workouts/w-1").template == "/workouts/{workout_id}"


def test_a_trailing_slash_is_a_different_route():
    assert CONTRACT.find("GET", "/weight/") and CONTRACT.find("GET", "/weight") is None
    assert CONTRACT.find("GET", "/workouts") and CONTRACT.find("GET", "/workouts/") is None


@pytest.mark.parametrize("op", CONTRACT.operations, ids=repr)
def test_the_sample_of_every_response_is_valid(op):
    """Self-check of the sample generator: what the fake answers by default is valid."""
    op.check_response(op.default_response())


@pytest.mark.parametrize("key", sorted(UNTYPED_RESPONSES))
def test_hand_written_response_shapes_are_removed_once_the_backend_types_them(key):
    """UNTYPED_RESPONSES only covers routes the backend declares without a schema."""
    method, template = key
    op = next(o for o in CONTRACT.operations if (o.method, o.template) == key)
    raw = op.raw["responses"]["200"]["content"]["application/json"]["schema"]
    typed = "$ref" in raw or "$ref" in raw.get("items", {}) or "properties" in raw
    assert not typed, f"{method} {template} now has a response model: delete its UNTYPED_RESPONSES entry"


# --------------------------------------------------------------------------
# Responses: the fixture is the oracle's input, so it must look like the backend
# --------------------------------------------------------------------------


def test_a_fixture_with_an_invented_field_is_rejected(fake):
    fake.set("/analytics/frequency", [{"exercise": "Press Banca", "muscle": "pecho", "sessions": 4}])
    with pytest.raises(ContractViolation, match="exercise"):
        read_tools.get_exercise_frequency({}, "u", None)
    fake.violations.clear()


def test_a_fixture_with_a_mistyped_field_is_rejected(fake):
    fake.set("/analytics/summary", {"workout_count": "five"})
    with pytest.raises(ContractViolation, match="not of type 'integer'"):
        read_tools.get_analytics_summary({}, "u", None)
    fake.violations.clear()


def test_a_removed_field_is_rejected(fake):
    """``fitbit_data`` was replaced by ``health_data``: no backend response has it any more."""
    fake.set("/workouts/w-1", {"id": "w-1", "fitbit_data": {"calories": 400}})
    with pytest.raises(ContractViolation, match="fitbit_data"):
        read_tools.get_workout_detail({"workout_id": "w-1"}, "u", None)
    fake.violations.clear()


def test_missing_required_fields_are_filled_with_valid_samples(fake):
    fake.set("/weight/", [{"weight_kg": 80.0}])
    entry = fake.get("/weight/")[0]
    assert entry["weight_kg"] == 80.0
    assert set(entry) >= {"id", "date", "weight_kg"}


def test_nested_objects_are_completed_too(fake):
    fake.set("/workouts/w-1", {"id": "w-1", "exercise_sets": [{"value": "80"}]})
    sets = fake.get("/workouts/w-1")["exercise_sets"]
    assert sets[0]["value"] == "80"
    assert "exercise_id" in sets[0]


def test_an_unset_path_answers_the_empty_response_of_its_route(fake):
    assert fake.get("/workouts") == []
    assert fake.get("/auth/me")["email"]  # an object route answers a full valid object


def test_an_error_envelope_is_a_valid_answer_of_every_route(fake):
    fake.set("/workouts", {"error": "backend HTTP 500", "detail": "boom"})
    assert fake.get("/workouts")["error"] == "backend HTTP 500"


def test_only_the_envelope_shape_passes_as_an_error():
    assert is_error_envelope({"error": "backend HTTP 500", "detail": ""})
    assert not is_error_envelope({"error": "x", "workouts": []})


def test_a_contract_violation_is_not_swallowed_by_except_exception(fake):
    """The tools catch ``Exception`` around some backend calls; the violation must get through."""
    assert not issubclass(ContractViolation, Exception)


# --------------------------------------------------------------------------
# Requests: method, path, query params and body the tools send
# --------------------------------------------------------------------------


def test_an_undeclared_query_param_is_rejected(fake):
    with pytest.raises(ContractViolation, match="does not declare the query param 'days'"):
        fake.get("/analytics/max-lifts", {"days": 3650})
    fake.violations.clear()


def test_a_query_param_out_of_range_is_rejected(fake):
    with pytest.raises(ContractViolation, match="days"):
        fake.get("/analytics/summary", {"days": 0})
    fake.violations.clear()


def test_a_body_with_an_unknown_field_is_rejected(fake):
    with pytest.raises(ContractViolation, match="weight"):
        fake.post("/weight/", json={"date": "2026-06-21", "weight": 88.0})
    fake.violations.clear()


def test_a_body_missing_a_required_field_is_rejected(fake):
    with pytest.raises(ContractViolation, match="weight_kg"):
        fake.post("/weight/", json={"date": "2026-06-21"})
    fake.violations.clear()


def test_a_route_without_a_body_rejects_one(fake):
    with pytest.raises(ContractViolation, match="takes no body"):
        fake.post("/workouts/w-1/sync-health", json={"x": 1})
    fake.violations.clear()


def test_the_tools_requests_follow_the_contract(fake):
    """End to end through real tools: no violation is recorded by a valid request."""
    fake.set("/weight/", {"id": "wl-1", "date": "2026-06-21", "weight_kg": 88.0})
    assert write_tools.log_weight({"date": "2026-06-21", "weight_kg": 88.0}, "t")["ok"] is True
    assert fake.violations == []
