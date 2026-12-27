"""``save_memory`` only proposes: nothing is stored until the user accepts it in the app."""

import pytest

import write_tools


@pytest.fixture
def no_http(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("save_memory must not send anything")

    for method in ("post", "put", "request"):
        monkeypatch.setattr(write_tools.httpx, method, refuse)


def test_it_returns_a_pending_confirmation_and_sends_nothing(no_http):
    result = write_tools.save_memory({"key": "injury", "value": "left shoulder"}, "tok")
    assert result["pending_confirmation"] is True and result["saved"] is False
    assert result["memory"] == {"key": "injury", "value": "left shoulder"}


@pytest.mark.parametrize("key, value", [("", "v"), ("k", "  "), ("k" * 101, "v"), ("k", "v" * 501), (None, "v")])
def test_a_memory_the_app_could_not_store_is_not_proposed(no_http, key, value):
    result = write_tools.save_memory({"key": key, "value": value}, "tok")
    assert "error" in result and "pending_confirmation" not in result
