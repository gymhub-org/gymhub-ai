"""create_workout, add_set_to_workout and get_exercise_history speak the set model.

One set is one row with ``reps`` / ``weight_kg`` / ``duration_s`` / ``distance_m`` as the
exercise's tracking type needs; the old ``value`` + ``measurement`` pair still works.
"""

import pytest
from resolve_fixtures import RESOLVE, matched

import read_tools
import write_tools

WORKOUT = {"title": "Day", "start_time": "2026-06-21T18:00:00", "end_time": "2026-06-21T19:00:00"}
STORED = {**WORKOUT, "id": "w-1", "exercise_sets": []}

# One valid set per tracking type, as the model would send it.
SETS_BY_TYPE = {
    "weight_reps": {"reps": 8, "weight_kg": 80},
    "reps": {"reps": 15},
    "duration": {"duration_s": 60},
    "weight_duration": {"weight_kg": 20, "duration_s": 45},
    "cardio": {"duration_s": 1800, "distance_m": 5000},
}


def _entry(id_="ex-1", name="Press Banca", tracking_type=None):
    return {"id": id_, "name": name, "slug": id_, "muscle_id": "m1", "muscle": {"id": "m1", "name": "pecho"},
            "tracking_type": tracking_type}


def _create(sets, name="Press Banca"):
    return write_tools.create_workout({**WORKOUT, "exercises": [{"exercise_name": name, "sets": sets}]}, "t")


def _posted_sets(fake):
    return [c for c in fake.calls if c[0] == "POST" and c[1] == "/workouts"][0][2]["exercise_sets"]


def _put_sets(fake):
    return [c for c in fake.calls if c[0] == "PUT" and c[1] == "/workouts/w-1"][0][2]["exercise_sets"]


def _stored_workout(*sets):
    return {**STORED, "exercise_sets": list(sets)}


def _row(**fields):
    """A stored set as the backend returns it: every field present, absent ones null."""
    base = {"id": "s", "exercise_id": "ex-0", "is_completed": True, "value": "", "measurement": "",
            "set_number": 1, "reps": None, "weight_kg": None, "duration_s": None, "distance_m": None}
    return {**base, **fields}


@pytest.fixture
def workout_ok(fake):
    fake.set(RESOLVE, matched(_entry()))
    fake.set("/workouts", STORED)


# --- create_workout ---------------------------------------------------------

@pytest.mark.parametrize("fields", SETS_BY_TYPE.values(), ids=SETS_BY_TYPE.keys())
def test_create_workout_sends_the_set_fields_of_each_tracking_type(fake, workout_ok, fields):
    out = _create([fields])
    assert out["success"] is True and out["sets_created"] == 1
    assert _posted_sets(fake) == [{"exercise_id": "ex-1", "is_completed": True, **fields}]


def test_create_workout_sends_one_row_per_set(fake, workout_ok):
    out = _create([{"reps": 8, "weight_kg": 80}, {"reps": 6, "weight_kg": 85}, {"reps": 5, "weight_kg": 0}])
    assert out["sets_created"] == 3
    assert [(s["reps"], s["weight_kg"]) for s in _posted_sets(fake)] == [(8, 80), (6, 85), (5, 0)]


def test_create_workout_accepts_numbers_written_as_text(fake, workout_ok):
    _create([{"reps": "8", "weight_kg": "82,5"}])
    assert _posted_sets(fake)[0]["reps"] == 8 and _posted_sets(fake)[0]["weight_kg"] == 82.5


def test_create_workout_still_accepts_the_old_value_measurement_shape(fake, workout_ok):
    _create([{"value": "80", "measurement": "kg"}, {"value": "60"}])
    assert _posted_sets(fake) == [
        {"exercise_id": "ex-1", "value": "80", "measurement": "kg", "is_completed": True},
        {"exercise_id": "ex-1", "value": "60", "measurement": "kg", "is_completed": True},
    ]


@pytest.mark.parametrize("bad", [
    {"reps": 8, "value": "80", "measurement": "kg"},
    {},
    {"reps": "many"},
], ids=["both-shapes", "empty", "not-a-number"])
def test_create_workout_rejects_a_bad_set_without_writing(fake, workout_ok, bad):
    out = _create([bad])
    assert "error" in out and "Press Banca" in out["error"]
    assert not [c for c in fake.calls if c[0] == "POST"]


def test_create_workout_returns_the_backend_message_when_the_set_does_not_fit_the_exercise(fake, workout_ok):
    fake.set("/workouts", {"error": "backend HTTP 422", "detail": "Set 1: weight_reps needs reps"})
    out = _create([{"weight_kg": 80}])
    assert out["detail"] == "Set 1: weight_reps needs reps" and "success" not in out


# --- add_set_to_workout -----------------------------------------------------

def _add(**kwargs):
    return write_tools.add_set_to_workout({"workout_id": "w-1", "exercise_name": "Press Banca", **kwargs}, "t")


@pytest.fixture
def add_ok(fake):
    fake.set(RESOLVE, matched(_entry()))
    fake.set_queue("/workouts/w-1", [_stored_workout(), STORED])


@pytest.mark.parametrize("fields", SETS_BY_TYPE.values(), ids=SETS_BY_TYPE.keys())
def test_add_set_sends_the_set_fields_of_each_tracking_type(fake, add_ok, fields):
    out = _add(**fields)
    assert out["success"] is True and out["total_sets"] == 1
    assert _put_sets(fake) == [{"exercise_id": "ex-1", "is_completed": True, **fields}]


def test_add_set_still_accepts_the_old_value_measurement_shape(fake, add_ok):
    out = _add(value="80", measurement="kg")
    assert out["success"] is True and out["set_added"] == "80 kg"
    assert _put_sets(fake) == [{"exercise_id": "ex-1", "value": "80", "measurement": "kg", "is_completed": True}]


def test_add_set_says_what_was_added_in_the_new_shape(fake, add_ok):
    assert _add(reps=8, weight_kg=80)["set_added"] == "8 reps, 80 kg"


@pytest.mark.parametrize("bad", [{}, {"reps": 8, "value": "80"}], ids=["empty", "both-shapes"])
def test_add_set_rejects_a_bad_set_without_writing(fake, add_ok, bad):
    assert "error" in _add(**bad)
    assert not [c for c in fake.calls if c[0] == "PUT"]


def test_add_set_keeps_the_reps_of_the_sets_already_stored(fake):
    fake.set(RESOLVE, matched(_entry("ex-2", "Aperturas")))
    fake.set_queue("/workouts/w-1", [_stored_workout(
        _row(exercise_id="ex-1", value="80", measurement="kg", reps=8, weight_kg=80.0),
    ), STORED])
    _add(exercise_name="Aperturas", reps=12, weight_kg=20)
    assert _put_sets(fake)[0] == {"exercise_id": "ex-1", "is_completed": True, "reps": 8, "weight_kg": 80.0}


def test_add_set_keeps_the_distance_of_a_stored_cardio_set(fake):
    fake.set(RESOLVE, matched(_entry("ex-2", "Aperturas")))
    fake.set_queue("/workouts/w-1", [_stored_workout(
        _row(exercise_id="ex-9", value="30", measurement="min", duration_s=1800.0, distance_m=5000.0),
    ), STORED])
    _add(exercise_name="Aperturas", reps=12, weight_kg=20)
    assert _put_sets(fake)[0] == {"exercise_id": "ex-9", "is_completed": True,
                                  "duration_s": 1800.0, "distance_m": 5000.0}


def test_add_set_resends_a_legacy_row_as_the_old_pair(fake):
    """A backfilled row (weight only, no reps) would fail a weight_reps check as set fields."""
    fake.set(RESOLVE, matched(_entry("ex-2", "Aperturas")))
    fake.set_queue("/workouts/w-1", [_stored_workout(
        _row(exercise_id="ex-1", value="75", measurement="kg", weight_kg=75.0),
        _row(exercise_id="ex-3", value="30", measurement="min", duration_s=1800.0),
        _row(exercise_id="ex-4", value="odd", measurement="tiempo"),
    ), STORED])
    _add(exercise_name="Aperturas", reps=12, weight_kg=20)
    assert _put_sets(fake)[:3] == [
        {"exercise_id": "ex-1", "is_completed": True, "value": "75", "measurement": "kg"},
        {"exercise_id": "ex-3", "is_completed": True, "value": "30", "measurement": "min"},
        {"exercise_id": "ex-4", "is_completed": True, "value": "odd", "measurement": "tiempo"},
    ]


# --- get_exercise_history ---------------------------------------------------

def _history(fake, rows):
    fake.set(RESOLVE, matched(_entry()))
    fake.set("/analytics/exercise-history/ex-1", rows)
    return read_tools.get_exercise_history({"exercise_name": "Press Banca", "days": 3650}, "u", None)


def _hrow(day="2026-06-21", **fields):
    base = {"date": f"{day}T18:00:00", "value": "", "measurement": "", "set_number": 1, "reps": None,
            "weight_kg": None, "duration_s": None, "distance_m": None, "metric": "weight_kg", "unit": "kg"}
    return {**base, **fields}


@pytest.mark.parametrize("fields,metric,unit", [
    ({"reps": 8, "weight_kg": 80.0}, "weight_kg", "kg"),
    ({"reps": 15}, "reps", "reps"),
    ({"duration_s": 60.0}, "duration_s", "s"),
    ({"weight_kg": 20.0, "duration_s": 45.0}, "weight_kg", "kg"),
    ({"duration_s": 1800.0, "distance_m": 5000.0}, "duration_s", "s"),
], ids=SETS_BY_TYPE.keys())
def test_history_shows_each_set_with_only_its_fields(fake, fields, metric, unit):
    out = _history(fake, [_hrow(**fields, metric=metric, unit=unit, value="x", measurement="y")])
    assert out["metric"] == metric and out["unit"] == unit
    assert out["history"] == [{"date": "2026-06-21", "sets": [{"set_number": 1, **fields}]}]


def test_history_orders_the_sets_of_a_session_by_set_number(fake):
    out = _history(fake, [
        _hrow(set_number=2, reps=6, weight_kg=85.0), _hrow(set_number=1, reps=8, weight_kg=80.0),
    ])
    assert [s["set_number"] for s in out["history"][0]["sets"]] == [1, 2]


def test_history_still_reads_legacy_rows(fake):
    out = _history(fake, [_hrow(set_number=None, value="80", measurement="kg"),
                          _hrow(day="2026-06-20", value="odd", measurement="tiempo")])
    assert out["history"][0]["sets"] == [{"value": "80", "measurement": "kg"}]
    assert out["history"][1]["sets"] == [{"set_number": 1, "value": "odd", "measurement": "tiempo"}]


def test_history_without_rows_has_no_metric(fake):
    out = _history(fake, [])
    assert out["history"] == [] and out["metric"] is None and out["unit"] is None


# --- the MCP wrappers -------------------------------------------------------

def test_add_set_wrapper_passes_the_set_fields_through_to_the_backend(fake, monkeypatch):
    import server

    monkeypatch.setattr(server, "TOKEN", "tok")
    fake.set(RESOLVE, matched(_entry()))
    fake.set_queue("/workouts/w-1", [_stored_workout(), STORED])
    wrapper = server.mcp._tool_manager.get_tool("add_set_to_workout").fn
    out = wrapper(workout_id="w-1", exercise_name="Press Banca", reps=8, weight_kg=80)
    assert out["success"] is True
    assert _put_sets(fake) == [{"exercise_id": "ex-1", "is_completed": True, "reps": 8, "weight_kg": 80}]


# --- the exercise's tracking type -------------------------------------------

BAD_FOR_TYPE = [
    ("weight_reps", {"weight_kg": 80}, "reps"),
    ("weight_reps", {"reps": 8, "weight_kg": 80, "duration_s": 5}, "duration_s"),
    ("reps", {"duration_s": 30}, "reps"),
    ("duration", {"reps": 5}, "duration_s"),
    ("weight_duration", {"weight_kg": 20}, "duration_s"),
    ("cardio", {"reps": 5}, "duration_s"),
]


@pytest.mark.parametrize("kind,fields,named", BAD_FOR_TYPE)
def test_create_workout_checks_the_set_against_the_tracking_type_before_writing(fake, kind, fields, named):
    fake.set(RESOLVE, matched(_entry(tracking_type=kind)))
    out = _create([fields])
    assert "error" in out and kind in out["error"] and named in out["error"]
    assert not [c for c in fake.calls if c[0] == "POST"]


@pytest.mark.parametrize("kind,fields,named", BAD_FOR_TYPE)
def test_add_set_checks_the_set_against_the_tracking_type_before_writing(fake, kind, fields, named):
    fake.set(RESOLVE, matched(_entry(tracking_type=kind)))
    fake.set_queue("/workouts/w-1", [_stored_workout(), STORED])
    out = _add(**fields)
    assert "error" in out and kind in out["error"] and named in out["error"]
    assert not [c for c in fake.calls if c[0] == "PUT"]


@pytest.mark.parametrize("kind", SETS_BY_TYPE)
def test_a_set_that_fits_its_tracking_type_is_written(fake, kind):
    fake.set(RESOLVE, matched(_entry(tracking_type=kind)))
    fake.set("/workouts", STORED)
    assert _create([SETS_BY_TYPE[kind]])["success"] is True


def test_bodyweight_reps_may_carry_a_weight(fake):
    fake.set(RESOLVE, matched(_entry(tracking_type="reps")))
    fake.set("/workouts", STORED)
    assert _create([{"reps": 8, "weight_kg": 10}])["success"] is True


def test_the_old_shape_is_not_checked_against_the_tracking_type(fake):
    fake.set(RESOLVE, matched(_entry(tracking_type="duration")))
    fake.set("/workouts", STORED)
    assert _create([{"value": "80", "measurement": "kg"}])["success"] is True


def test_an_exercise_without_tracking_type_is_left_to_the_backend(fake):
    fake.set(RESOLVE, matched(_entry(tracking_type=None)))
    fake.set("/workouts", STORED)
    assert _create([{"weight_kg": 80}])["success"] is True
