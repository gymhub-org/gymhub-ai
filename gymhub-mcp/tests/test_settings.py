"""Environment reading of the MCP process."""

import settings


def test_backend_url_default_and_trailing_slash(monkeypatch):
    monkeypatch.delenv("BACKEND_URL", raising=False)
    assert settings.backend_url() == "http://localhost:8000"
    monkeypatch.setenv("BACKEND_URL", "http://backend:8000/")
    assert settings.backend_url() == "http://backend:8000"


def test_token_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("GYMHUB_TOKEN", "tok")
    assert settings.gymhub_token() == "tok"
    monkeypatch.delenv("GYMHUB_TOKEN")
    assert settings.gymhub_token() == ""
