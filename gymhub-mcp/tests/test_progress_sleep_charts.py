"""``show_chart`` for ``weight_progress`` and ``sleep`` (spec chat-generative-ui 3.3 and 5.2)."""

from datetime import datetime, timedelta, timezone

import pytest
from card_schema import validate
from resolve_fixtures import RESOLVE, ambiguous, matched, unknown

import card_tools

PROGRESS = "/analytics/weight-progress"
SLEEP = "/health/sleep"
BENCH = {"id": "11111111-1111-4111-8111-111111111111", "name": "Press Banca", "slug": "press-banca",
         "muscle_id": "m1", "muscle": {"id": "m1", "name": "pecho"}, "tracking_type": "weight_reps"}


def _day(days_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%d")


def _point(days_ago: int, value: float) -> dict:
    return {"date": f"{_day(days_ago)}T18:00:00", "value": value, "metric": "weight_kg", "unit": "kg"}


def _night(days_ago: int, asleep: int, efficiency=90) -> dict:
    night = {"id": f"s{days_ago}", "user_id": "u1", "date": _day(days_ago), "duration_ms": (asleep + 30) * 60_000,
             "minutes_asleep": asleep, "is_main_sleep": True}
    return night if efficiency is None else {**night, "efficiency": efficiency}


def _progress(fake, points, name="press banca", **args):
    fake.set(RESOLVE, matched(BENCH))
    fake.set(PROGRESS, points)
    return card_tools.show_chart({"chart_id": "weight_progress", "exercise_name": name, **args})


def test_weight_progress_is_a_chart_of_one_exercise(fake):
    out = _progress(fake, [_point(10, 70.0), _point(2, 85.0)], days=30, title="Banca", alt="Progreso")

    card = validate(out["card"])
    assert card["data"]["points"] == [
        {"date": _day(10), "value": 70.0, "metric": "weight_kg", "unit": "kg"},
        {"date": _day(2), "value": 85.0, "metric": "weight_kg", "unit": "kg"},
    ]
    assert (card["data"]["metric"], card["data"]["unit"], card["data"]["period_days"]) == ("weight_kg", "kg", 30)
    assert fake.params_for(PROGRESS) == {"exercise_id": BENCH["id"], "days": 30}
    for fact in ("Press Banca", "from 70 kg", "to 85 kg", "min 70", "max 85", "up"):
        assert fact in out["summary"]


@pytest.mark.parametrize("answer", [unknown(), ambiguous(BENCH, {**BENCH, "id": "2", "name": "Press Inclinado"})],
                         ids=["unknown", "ambiguous"])
def test_an_exercise_that_is_not_certain_gives_no_chart(fake, answer):
    fake.set(RESOLVE, answer)
    out = card_tools.show_chart({"chart_id": "weight_progress", "exercise_name": "press"})
    assert out["error"] and "card" not in out
    assert not fake.calls_for(PROGRESS)


def test_weight_progress_needs_an_exercise_name(fake):
    out = card_tools.show_chart({"chart_id": "weight_progress"})
    assert "exercise_name" in out["error"] and "card" not in out
    assert fake.calls == []


def test_sleep_is_a_chart_of_nights_oldest_first(fake):
    fake.set(SLEEP, [_night(1, 480, 95), _night(2, 0, None), _night(3, 360, 80)])
    out = card_tools.show_chart({"chart_id": "sleep", "days": 14, "title": "Sueño", "alt": "Sueño"})

    assert validate(out["card"])["data"]["points"] == [
        {"date": _day(3), "duration_min": 360, "efficiency": 80},
        {"date": _day(2), "duration_min": 30},
        {"date": _day(1), "duration_min": 480, "efficiency": 95},
    ]
    assert fake.params_for(SLEEP) == {"days": 14}
    for fact in ("3 nights", "from 6 h", "to 8 h", "min 0.5 h", "max 8 h", "trend down"):
        assert fact in out["summary"]


@pytest.mark.parametrize("chart_id", ["weight_progress", "sleep"])
def test_without_data_it_is_still_a_card_that_says_so(fake, chart_id):
    fake.set(SLEEP, [])
    out = _progress(fake, []) if chart_id == "weight_progress" else card_tools.show_chart({"chart_id": chart_id})
    assert out["card"]["data"]["points"] == [] and "no data" in out["summary"]


@pytest.mark.parametrize("asked, used", [(5000, 365), (0, 1)])
def test_the_period_stays_within_a_year(fake, asked, used):
    fake.set(SLEEP, [])
    card_tools.show_chart({"chart_id": "sleep", "days": asked})
    assert fake.params_for(SLEEP) == {"days": used}
