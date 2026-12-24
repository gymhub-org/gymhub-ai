"""Catalog tools and the locale: exercise detail, search, localized names, the profile's language."""

from resolve_fixtures import RESOLVE, ambiguous, entry, matched, unknown

import read_tools
import write_tools

BENCH = {**entry("ex-1", "Press Banca", display_name="Bench Press", muscle="pecho"), "tracking_type": "weight_reps"}
PLANK = {**entry("ex-2", "Plancha", display_name="Plank", muscle="abdomen"), "tracking_type": "duration"}
CURL = {**entry("ex-3", "Curl Biceps", display_name="Biceps Curl", muscle="biceps"), "tracking_type": "weight_reps"}
CATALOG = [BENCH, PLANK, CURL]

DETAIL = {
    "id": "ex-1", "slug": "ex-1", "name": "Press Banca", "display_name": "Bench Press",
    "tracking_type": "weight_reps",
    "muscles": [{"slug": "pecho", "display_name": "Chest", "role": "primary"},
                {"slug": "triceps", "display_name": "Triceps", "role": "secondary"}],
    "info": {"level": "beginner", "equipment": "barbell", "mechanic": "compound", "force": "push", "category": "strength"},
    "instructions": ["Lie on the bench.", "Lower the bar to the chest.", "Press up."],
    "instructions_locale": "en",
}


def _params(fake, path):
    return [p for _, _, p in fake.calls_for(path)]


# --- get_exercise_detail ----------------------------------------------------

def test_detail_reads_the_exercise_the_name_resolves_to(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/exercises/ex-1", DETAIL)
    out = read_tools.get_exercise_detail({"exercise_name": "Bench Press"}, "u", None)
    assert out == {
        "exercise": "Bench Press",
        "tracking_type": "weight_reps",
        "muscles": [{"name": "Chest", "role": "primary"}, {"name": "Triceps", "role": "secondary"}],
        "info": {"level": "beginner", "equipment": "barbell", "mechanic": "compound", "force": "push",
                 "category": "strength"},
        "instructions": ["Lie on the bench.", "Lower the bar to the chest.", "Press up."],
        "instructions_locale": "en",
    }


def test_detail_leaves_out_the_info_a_legacy_exercise_does_not_have(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/exercises/ex-1", {**DETAIL, "info": {"level": None, "equipment": None, "mechanic": None,
                                                    "force": None, "category": None},
                                 "instructions": [], "instructions_locale": None})
    out = read_tools.get_exercise_detail({"exercise_name": "Bench Press"}, "u", None)
    assert out["info"] == {} and out["instructions"] == []


def test_detail_passes_lang_to_the_resolver_and_the_detail(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/exercises/ex-1", DETAIL)
    read_tools.get_exercise_detail({"exercise_name": "Bench Press", "lang": "EN"}, "u", None)
    assert _params(fake, RESOLVE)[0]["lang"] == "en"
    assert _params(fake, "/exercises/ex-1")[0] == {"lang": "en"}


def test_detail_without_lang_leaves_the_locale_to_the_backend(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/exercises/ex-1", DETAIL)
    read_tools.get_exercise_detail({"exercise_name": "Bench Press"}, "u", None)
    assert "lang" not in (_params(fake, RESOLVE)[0] or {})
    assert not _params(fake, "/exercises/ex-1")[0]


def test_detail_rejects_an_unsupported_lang_without_calling_the_backend(fake):
    out = read_tools.get_exercise_detail({"exercise_name": "Bench Press", "lang": "fr"}, "u", None)
    assert "error" in out and not fake.calls


def test_detail_of_an_ambiguous_or_unknown_name_is_the_resolver_answer(fake):
    fake.set(RESOLVE, ambiguous(CURL, BENCH))
    assert read_tools.get_exercise_detail({"exercise_name": "curl"}, "u", None)["status"] == "ambiguous"
    fake.set(RESOLVE, unknown())
    assert read_tools.get_exercise_detail({"exercise_name": "zzz"}, "u", None)["status"] == "unknown"
    assert not fake.calls_for("/exercises/ex-1")


def test_detail_passes_a_backend_error_on(fake):
    fake.set(RESOLVE, matched(BENCH))
    fake.set("/exercises/ex-1", {"error": "backend HTTP 404", "detail": "Exercise not found"})
    assert read_tools.get_exercise_detail({"exercise_name": "Bench Press"}, "u", None)["error"] == "backend HTTP 404"


# --- search_exercises (GET /exercises/search) ---------------------------------

SEARCH = "/exercises/search"


def _hit(ex, **extra):
    return {**ex, "status": "active", "equipment": None, "matched_name": None, **extra}


def _page(*hits, total=None):
    return {"items": list(hits), "total": len(hits) if total is None else total, "limit": 20, "offset": 0}


def test_search_returns_the_names_muscle_and_tracking_type_of_each_hit(fake):
    fake.set(SEARCH, _page(_hit(BENCH, equipment="barbell", matched_name="Press Banca"), _hit(PLANK)))
    out = read_tools.search_exercises({"query": "press"}, "u", None)
    assert out["total_matches"] == 2
    assert out["matches"] == [
        {"name": "Bench Press", "muscle": "pecho", "tracking_type": "weight_reps", "equipment": "barbell",
         "matched_name": "Press Banca"},
        {"name": "Plank", "muscle": "abdomen", "tracking_type": "duration"},
    ]


def test_search_sends_the_words_muscle_equipment_and_a_limit(fake):
    fake.set(SEARCH, _page())
    read_tools.search_exercises({"query": " bench ", "muscle": "pecho", "equipment": "barbell"}, "u", None)
    assert _params(fake, SEARCH)[0] == {"q": "bench", "muscle": "pecho", "equipment": "barbell", "limit": 20}


def test_search_without_filters_browses_nothing_and_asks_for_one(fake):
    out = read_tools.search_exercises({"query": "  "}, "u", None)
    assert "error" in out and not fake.calls


def test_search_by_muscle_alone_is_allowed(fake):
    fake.set(SEARCH, _page(_hit(PLANK)))
    assert read_tools.search_exercises({"muscle": "abdomen"}, "u", None)["total_matches"] == 1
    assert _params(fake, SEARCH)[0] == {"q": "", "muscle": "abdomen", "limit": 20}


def test_search_passes_lang_and_leaves_it_out_otherwise(fake):
    fake.set(SEARCH, _page())
    read_tools.search_exercises({"query": "x", "lang": "EN"}, "u", None)
    read_tools.search_exercises({"query": "x"}, "u", None)
    first, second = _params(fake, SEARCH)
    assert first["lang"] == "en" and "lang" not in second


def test_search_rejects_an_unsupported_lang_without_calling_the_backend(fake):
    assert "error" in read_tools.search_exercises({"query": "x", "lang": "fr"}, "u", None)
    assert not fake.calls


def test_search_says_when_there_are_more_matches_than_shown(fake):
    fake.set(SEARCH, _page(*[_hit(entry(f"e{i}", f"Remo {i}", muscle="espalda")) for i in range(20)], total=57))
    out = read_tools.search_exercises({"query": "remo"}, "u", None)
    assert len(out["matches"]) == 20 and out["total_matches"] == 57 and out["more_available"] is True


def test_search_with_no_hits_is_an_empty_answer_not_an_error(fake):
    fake.set(SEARCH, _page())
    assert read_tools.search_exercises({"query": "zzz"}, "u", None) == {"matches": [], "total_matches": 0}


def test_search_passes_a_backend_error_on(fake):
    fake.set(SEARCH, {"error": "backend HTTP 500", "detail": "boom"})
    assert read_tools.search_exercises({"query": "x"}, "u", None)["error"] == "backend HTTP 500"


# --- localized names --------------------------------------------------------

def test_list_exercises_shows_the_names_in_the_user_language(fake):
    fake.set("/exercises", CATALOG)
    fake.set("/muscles", [{"id": "m-pecho", "name": "pecho", "display_name": "Chest", "slug": "pecho"},
                          {"id": "m-abdomen", "name": "abdomen", "display_name": "Abs", "slug": "abdomen"},
                          {"id": "m-biceps", "name": "biceps", "display_name": None, "slug": "biceps"}])
    out = read_tools.list_exercises({}, "u", None)
    assert out["by_muscle"] == {"Chest": ["Bench Press"], "Abs": ["Plank"], "biceps": ["Biceps Curl"]}
    assert out["total"] == 3


def test_list_exercises_filters_by_the_muscle_in_either_language(fake):
    fake.set("/exercises", CATALOG)
    fake.set("/muscles", [{"id": "m-pecho", "name": "pecho", "display_name": "Chest", "slug": "pecho"}])
    assert read_tools.list_exercises({"muscle_name": "chest"}, "u", None)["total"] == 1
    assert read_tools.list_exercises({"muscle_name": "pecho"}, "u", None)["total"] == 1


def test_list_exercises_and_muscles_pass_lang(fake):
    fake.set("/exercises", CATALOG)
    fake.set("/muscles", [{"id": "m1", "name": "pecho", "display_name": "Chest", "slug": "pecho"}])
    read_tools.list_exercises({"lang": "en"}, "u", None)
    assert _params(fake, "/exercises")[0] == {"lang": "en"} and _params(fake, "/muscles")[0] == {"lang": "en"}
    assert read_tools.list_muscles({"lang": "en"}, "u", None) == {"muscles": ["Chest"]}


def test_list_muscles_falls_back_to_the_stored_name(fake):
    fake.set("/muscles", [{"id": "m1", "name": "pecho", "display_name": None, "slug": "pecho"}])
    assert read_tools.list_muscles({}, "u", None) == {"muscles": ["pecho"]}


def test_request_exercise_finds_the_muscle_by_its_translated_name(fake):
    fake.set(RESOLVE, unknown())
    fake.set("/muscles", [{"id": "m-pecho", "name": "pecho", "display_name": "Chest", "slug": "pecho"}])
    fake.set("/exercise-requests", {"id": "r1", "status": "pending", "type": "exercise", "exercise_name": "Fly"})
    out = write_tools.request_exercise({"exercise_name": "Fly", "muscle_name": "chest"}, "t")
    assert out["ok"] is True
    assert fake.calls_for("/exercise-requests", "POST")[0][2]["muscle_id"] == "m-pecho"


# --- profile, units, volume -------------------------------------------------

def test_profile_tells_the_language_and_the_health_connection(fake):
    fake.set("/auth/me", {"id": "u", "name": "Ana", "email": "a@b.c", "height_cm": 170.0, "locale": "en",
                          "health_connected": True})
    out = read_tools.get_user_profile({}, "u", None)
    assert out["locale"] == "en" and out["health_connected"] is True


def test_weight_progress_reports_the_unit_of_the_exercise(fake):
    fake.set(RESOLVE, matched(PLANK))
    fake.set("/analytics/weight-progress", [
        {"date": "2026-06-01T10:00:00", "value": 60.0, "metric": "duration_s", "unit": "s"}])
    out = read_tools.get_weight_progress({"exercise_name": "Plank"}, "u", None)
    assert out["unit"] == "s" and out["metric"] == "duration_s"
    assert out["data"] == [{"date": "2026-06-01", "max_value": 60.0}]


def test_volume_trend_tells_which_sessions_are_estimates(fake):
    fake.set("/analytics/volume-trend", [
        {"date": "2026-06-01", "volume": 4000.0, "volume_kind": "load"},
        {"date": "2026-06-02", "volume": 900.0, "volume_kind": "legacy"}])
    out = read_tools.get_volume_trend({"days": 30}, "u", None)
    assert [s["volume_kind"] for s in out["sessions"]] == ["load", "legacy"]
    assert "legacy" in out["volume_kind_note"]
