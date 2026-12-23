"""sync_pending_cardio: reads the pending list, pushes it in one call, maps the counters."""

import write_tools

PENDING = "/workouts/cardio-pending"
SYNC = "/workouts/sync-cardio-to-calendar"


def _pending(*ids):
    return [{"id": i, "title": f"Run {i}", "activity_name": "Run"} for i in ids]


def test_nothing_pending_makes_no_post(fake):
    fake.set(PENDING, [])
    out = write_tools.sync_pending_cardio({}, "t")
    assert out["success"] is True and out["synced"] == 0
    assert fake.calls == [("GET", PENDING, None)]


def test_all_pending_ids_go_in_one_post_and_the_counters_are_mapped(fake):
    fake.set(PENDING, _pending("w-1", "w-2"))
    fake.set(SYNC, {"synced": 1, "failed": 0, "already_synced": 1})
    out = write_tools.sync_pending_cardio({}, "t")
    assert fake.calls == [("GET", PENDING, None), ("POST", SYNC, {"workout_ids": ["w-1", "w-2"]})]
    assert out["success"] is True
    assert (out["synced"], out["already_synced"], out["failed"]) == (1, 1, 0)
    assert out["message"] == "1 cardio(s) subido(s) al calendario de Google."


def test_an_item_with_an_empty_id_is_skipped(fake):
    fake.set(PENDING, [{"id": "", "title": "empty id"}, *_pending("w-1")])
    fake.set(SYNC, {"synced": 1, "failed": 0, "already_synced": 0})
    write_tools.sync_pending_cardio({}, "t")
    assert fake.calls[-1] == ("POST", SYNC, {"workout_ids": ["w-1"]})


def test_failures_reported_by_the_backend_are_returned(fake):
    fake.set(PENDING, _pending("w-1", "w-2"))
    fake.set(SYNC, {"synced": 1, "failed": 1, "already_synced": 0})
    out = write_tools.sync_pending_cardio({}, "t")
    assert (out["synced"], out["failed"]) == (1, 1)


def test_an_error_reading_the_pending_list_is_propagated_without_a_post(fake):
    fake.set(PENDING, {"error": "backend HTTP 500", "detail": "boom"})
    out = write_tools.sync_pending_cardio({}, "t")
    assert out == {"error": "backend HTTP 500", "detail": "boom"}
    assert [c[0] for c in fake.calls] == ["GET"]


def test_a_failed_post_is_an_error_not_a_success(fake):
    fake.set(PENDING, _pending("w-1"))
    fake.set(SYNC, {"error": "backend HTTP 502", "detail": "calendar down"})
    out = write_tools.sync_pending_cardio({}, "t")
    assert out["error"] == "backend HTTP 502"
    assert "success" not in out
