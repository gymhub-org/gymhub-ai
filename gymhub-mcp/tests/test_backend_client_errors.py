"""Backend error envelopes: Google Health codes become clear, actionable messages."""

import httpx
import pytest

import backend_client


def _mock_response(monkeypatch, status, json_body):
    def fake_request(method, url, **kwargs):
        return httpx.Response(status, json=json_body, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", fake_request)


@pytest.mark.parametrize("code,expected", [
    ("GOOGLE_HEALTH_REAUTH_REQUIRED", "reconnect"),
    ("GOOGLE_HEALTH_SCOPE_MISSING", "reconnect"),
    ("GOOGLE_HEALTH_ACCOUNT_NOT_LINKED", "no Google Health profile"),
    ("GOOGLE_HEALTH_RATE_LIMITED", "rate limit"),
    ("GOOGLE_HEALTH_UNAVAILABLE", "temporarily unavailable"),
    ("GOOGLE_HEALTH_REJECTED", "rejected"),
    ("GOOGLE_HEALTH_RESPONSE_INVALID", "invalid response"),
])
def test_google_health_codes_get_a_clear_message(monkeypatch, code, expected):
    _mock_response(monkeypatch, 409, {"detail": {"stage": "fitbit_auth", "code": code,
                                                    "message": "raw", "retryable": False}})
    out = backend_client.get("/health/sync-status")
    assert backend_client.is_error(out)
    assert out["code"] == code
    assert expected.lower() in out["message"].lower()


def test_reconnect_codes_are_flagged(monkeypatch):
    _mock_response(monkeypatch, 401, {"detail": {"code": "GOOGLE_HEALTH_REAUTH_REQUIRED"}})
    out = backend_client.post("/workouts/w1/sync-health")
    assert out["reconnect_required"] is True


def test_other_errors_keep_the_old_shape(monkeypatch):
    _mock_response(monkeypatch, 404, {"detail": "Not found"})
    out = backend_client.get("/workouts/x")
    assert out["error"] == "backend HTTP 404"
    assert "code" not in out
