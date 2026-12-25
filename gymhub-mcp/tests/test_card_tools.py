"""Card tools: read-only, they only build card DATA from the backend (spec chat-generative-ui 5.2)."""

import card_tools

BACKEND_PATH = {
    "volume_trend": "/analytics/volume-trend",
    "muscle_balance": "/analytics/muscle-balance",
    "workout_frequency": "/analytics/workout-frequency",
    "session_duration": "/analytics/session-durations",
}


def test_volume_trend_card_has_the_shape_the_browser_guards(fake):
    fake.set("/analytics/volume-trend", [
        {"date": "2026-03-01T00:00:00", "volume": 1000.0, "volume_kind": "load"},
        {"date": "2026-03-04T00:00:00", "volume": 1500.0, "volume_kind": "load"},
    ])
    out = card_tools.show_chart({"chart_id": "volume_trend", "days": 30, "title": "Volumen", "alt": "Volumen por sesion"})
    card = out["card"]
    assert card["kind"] == "chart" and card["version"] == 1
    data = card["data"]
    assert data["chart_id"] == "volume_trend" and data["period_days"] == 30
    assert (data["title"], data["alt"]) == ("Volumen", "Volumen por sesion")
    assert data["points"] == [
        {"date": "2026-03-01", "volume": 1000.0, "volume_kind": "load"},
        {"date": "2026-03-04", "volume": 1500.0, "volume_kind": "load"},
    ]
    assert len(data["as_of"]) == 10
    assert fake.params_for("/analytics/volume-trend") == {"days": 30}


def test_the_summary_carries_the_facts_the_model_comments(fake):
    fake.set("/analytics/volume-trend", [
        {"date": "2026-03-01T00:00:00", "volume": 1000.0, "volume_kind": "load"},
        {"date": "2026-03-04T00:00:00", "volume": 1500.0, "volume_kind": "load"},
    ])
    summary = card_tools.show_chart({"chart_id": "volume_trend"})["summary"]
    for fact in ("2 sessions", "1000", "1500", "+50%", "up"):
        assert fact in summary


def test_muscle_balance_keeps_the_display_name_and_totals_per_muscle(fake):
    fake.set("/analytics/muscle-balance", [
        {"week": "2026-03-02", "muscle": "chest", "muscle_display_name": "Pecho", "volume": 4000.0},
        {"week": "2026-03-09", "muscle": "chest", "muscle_display_name": "Pecho", "volume": 1000.0},
        {"week": "2026-03-02", "muscle": "back", "muscle_display_name": "Espalda", "volume": 2000.0},
    ])
    out = card_tools.show_chart({"chart_id": "muscle_balance"})
    assert out["card"]["data"]["points"][0] == {
        "week": "2026-03-02", "muscle": "chest", "muscle_display_name": "Pecho", "volume": 4000.0,
    }
    assert "Pecho" in out["summary"] and "5000" in out["summary"]


def test_workout_frequency_and_session_duration_points(fake):
    fake.set("/analytics/workout-frequency", [{"week": "2026-03-02", "count": 3}, {"week": "2026-03-09", "count": 5}])
    freq = card_tools.show_chart({"chart_id": "workout_frequency"})
    assert freq["card"]["data"]["points"] == [{"week": "2026-03-02", "count": 3}, {"week": "2026-03-09", "count": 5}]
    assert "4" in freq["summary"]  # average per week

    fake.set("/analytics/session-durations", [{"date": "2026-03-01T18:00:00", "duration_min": 60.0},
                                              {"date": "2026-03-03T18:00:00", "duration_min": 90.0}])
    dur = card_tools.show_chart({"chart_id": "session_duration"})
    assert dur["card"]["data"]["points"] == [
        {"date": "2026-03-01", "duration_min": 60.0}, {"date": "2026-03-03", "duration_min": 90.0},
    ]
    assert "75" in dur["summary"]


def test_a_chart_without_data_is_still_a_card_and_says_so(fake):
    fake.set("/analytics/workout-frequency", [])
    out = card_tools.show_chart({"chart_id": "workout_frequency"})
    assert out["card"]["data"]["points"] == []
    assert "no data" in out["summary"].lower()


def test_title_and_alt_are_left_out_when_the_model_gives_none(fake):
    """The ai-server fills them in the user's language: the tool knows no locale and writes no English."""
    data = card_tools.show_chart({"chart_id": "workout_frequency"})["card"]["data"]
    assert "title" not in data and "alt" not in data
    blank = card_tools.show_chart({"chart_id": "workout_frequency", "title": " ", "alt": "<b></b>"})["card"]["data"]
    assert "title" not in blank and "alt" not in blank


def test_title_and_alt_are_limited_to_plain_short_text(fake):
    out = card_tools.show_chart({"chart_id": "workout_frequency", "title": "x" * 500, "alt": "<b>hi</b> see https://x.io"})
    data = out["card"]["data"]
    assert len(data["title"]) <= 200
    assert "<" not in data["alt"] and "https://" not in data["alt"]


def test_days_are_bounded(fake):
    card_tools.show_chart({"chart_id": "workout_frequency", "days": 99999})
    assert fake.params_for("/analytics/workout-frequency")["days"] == 365


def test_points_are_capped_at_400_keeping_the_latest(fake):
    fake.set("/analytics/session-durations", [
        {"date": f"2026-01-01T00:00:{i % 60:02d}", "duration_min": float(i)} for i in range(450)
    ])
    points = card_tools.show_chart({"chart_id": "session_duration"})["card"]["data"]["points"]
    assert len(points) == 400 and points[-1]["duration_min"] == 449.0


def test_an_unknown_chart_id_is_an_error_without_a_card(fake):
    for bad in ("hologram", "", None):
        out = card_tools.show_chart({"chart_id": bad})
        assert "error" in out and "card" not in out
    assert fake.calls == []


def test_a_backend_error_is_returned_without_a_card(fake):
    fake.set("/analytics/workout-frequency", {"error": "backend HTTP 500", "detail": ""})
    out = card_tools.show_chart({"chart_id": "workout_frequency"})
    assert "error" in out and "card" not in out


def test_the_tools_never_write(fake):
    for chart_id in BACKEND_PATH:
        card_tools.show_chart({"chart_id": chart_id})
    assert {m for m, _p, _d in fake.calls} == {"GET"}
