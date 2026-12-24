"""Card schemas (chat-generative-ui 3.3, 3.4): what the server accepts as a card."""

import copy

import pytest

import cards

UUID = "6f1c0a52-0000-4000-8000-000000000001"

CHART = {"kind": "chart", "version": 1, "data": {
    "chart_id": "volume_trend", "title": "Volume", "alt": "Volume rose 10% in 90 days",
    "period_days": 90, "as_of": "2026-12-24",
    "points": [{"date": "2026-12-01", "value": 100.0, "volume_kind": "sets"}],
}}
PLAN = {"kind": "weekly_plan", "version": 1, "data": {
    "title": "Push week", "days": [{
        "date": "2027-01-04", "start_time": "18:00", "end_time": "19:00", "title": "Chest",
        "exercises": [{"exercise_id": UUID, "name": "Bench press", "tracking_type": "weight_reps",
                       "sets": [{"reps": 8, "weight_kg": 60.0}]}],
    }],
}}
PR = {"kind": "pr", "version": 1, "data": {
    "exercise_id": UUID, "name": "Bench press", "metric": "weight", "value": 85.0, "unit": "kg",
    "achieved_at": "2026-12-20",
}}
SUMMARY = {"kind": "workout_summary", "version": 1, "data": {
    "workout_id": UUID, "title": "Push", "date": "2026-12-20",
    "exercises": [{"name": "Bench press", "sets_text": "3x8 60 kg", "is_pr": True}],
}}
REPLIES = {"kind": "quick_replies", "version": 1, "data": {
    "items": [{"label": "Yes", "message": "Yes, please"}]}}


@pytest.mark.parametrize("card", [CHART, PLAN, PR, SUMMARY, REPLIES], ids=lambda c: c["kind"])
def test_a_valid_card_of_every_kind_is_accepted(card):
    assert cards.validate(copy.deepcopy(card)) == card


def test_an_unknown_kind_is_rejected():
    with pytest.raises(cards.CardError):
        cards.validate({"kind": "html", "version": 1, "data": {}})


def test_a_higher_version_than_supported_is_rejected():
    with pytest.raises(cards.CardError):
        cards.validate({**PR, "version": 2})


def test_an_extra_field_is_rejected():
    bad = copy.deepcopy(PR)
    bad["data"]["extra"] = "x"
    with pytest.raises(cards.CardError):
        cards.validate(bad)


def test_the_envelope_rejects_extra_fields_too():
    with pytest.raises(cards.CardError):
        cards.validate({**PR, "script": "x"})


def test_a_card_over_16_kb_is_rejected():
    big = copy.deepcopy(CHART)
    big["data"]["points"] = [{f"k{i}": "y" * 150 for i in range(5)}] * 40
    with pytest.raises(cards.CardError):
        cards.validate(big)


def test_chart_points_are_capped_at_400():
    bad = copy.deepcopy(CHART)
    bad["data"]["points"] = [{"date": "2026-12-01", "value": 1}] * 401
    with pytest.raises(cards.CardError):
        cards.validate(bad)


def test_strings_are_capped_at_200_chars():
    bad = copy.deepcopy(PR)
    bad["data"]["name"] = "x" * 201
    with pytest.raises(cards.CardError):
        cards.validate(bad)


def test_a_plan_is_capped_at_seven_days_twelve_exercises_ten_sets():
    day = PLAN["data"]["days"][0]
    too_many_days = copy.deepcopy(PLAN)
    too_many_days["data"]["days"] = [day] * 8
    too_many_exercises = copy.deepcopy(PLAN)
    too_many_exercises["data"]["days"][0]["exercises"] = day["exercises"] * 13
    too_many_sets = copy.deepcopy(PLAN)
    too_many_sets["data"]["days"][0]["exercises"][0]["sets"] = [{"reps": 1}] * 11
    for bad in (too_many_days, too_many_exercises, too_many_sets):
        with pytest.raises(cards.CardError):
            cards.validate(bad)


def test_exercise_ids_must_be_uuids():
    bad = copy.deepcopy(PR)
    bad["data"]["exercise_id"] = "bench"
    with pytest.raises(cards.CardError):
        cards.validate(bad)


def test_urls_and_html_are_not_accepted_in_text_fields():
    for text in ("see https://evil.example", "<script>alert(1)</script>", "<b>x</b>"):
        bad = copy.deepcopy(PR)
        bad["data"]["name"] = text
        with pytest.raises(cards.CardError):
            cards.validate(bad)


def test_quick_replies_are_limited_to_four_short_items():
    five = {"kind": "quick_replies", "version": 1,
            "data": {"items": [{"label": "a", "message": "b"}] * 5}}
    long_label = {"kind": "quick_replies", "version": 1,
                  "data": {"items": [{"label": "x" * 41, "message": "b"}]}}
    long_message = {"kind": "quick_replies", "version": 1,
                    "data": {"items": [{"label": "a", "message": "x" * 201}]}}
    for bad in (five, long_label, long_message):
        with pytest.raises(cards.CardError):
            cards.validate(bad)


def test_an_empty_plan_is_rejected():
    bad = copy.deepcopy(PLAN)
    bad["data"]["days"] = []
    with pytest.raises(cards.CardError):
        cards.validate(bad)
