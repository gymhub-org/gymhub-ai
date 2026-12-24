"""Environment reading of the MCP process."""

import settings


def test_backend_url_default_and_trailing_slash(monkeypatch):
    monkeypatch.delenv("BACKEND_URL", raising=False)
    assert settings.backend_url() == "http://localhost:8000"
    monkeypatch.setenv("BACKEND_URL", "http://backend:8000/")
    assert settings.backend_url() == "http://backend:8000"


def test_token_and_user_id_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("GYMHUB_TOKEN", "tok")
    monkeypatch.setenv("GYMHUB_USER_ID", "u-1")
    assert (settings.gymhub_token(), settings.gymhub_user_id()) == ("tok", "u-1")
    monkeypatch.delenv("GYMHUB_TOKEN")
    monkeypatch.delenv("GYMHUB_USER_ID")
    assert (settings.gymhub_token(), settings.gymhub_user_id()) == ("", "")
