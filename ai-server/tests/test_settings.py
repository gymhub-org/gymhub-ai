"""Environment reading: defaults, precedence and trailing slashes, read when called."""

from pathlib import Path

import pytest

import settings


def test_backend_url_default_and_trailing_slash(monkeypatch):
    monkeypatch.delenv("BACKEND_URL", raising=False)
    assert settings.backend_url() == "http://localhost:8000"
    monkeypatch.setenv("BACKEND_URL", "http://backend:8000/")
    assert settings.backend_url() == "http://backend:8000"


def test_values_are_read_when_called_not_at_import(monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "model-a")
    first = settings.gemini_model()
    monkeypatch.setenv("GEMINI_MODEL", "model-b")
    assert (first, settings.gemini_model()) == ("model-a", "model-b")


def test_gemini_defaults(monkeypatch):
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert settings.gemini_model() == "gemini-2.0-flash" and settings.gemini_api_key() == ""


def test_log_level_is_upper_cased(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "debug")
    assert settings.log_level() == "DEBUG"
    monkeypatch.delenv("LOG_LEVEL")
    assert settings.log_level() == "INFO"


def test_build_identity_defaults_and_short_commit(monkeypatch):
    for name in ("APP_VERSION", "GIT_COMMIT"):
        monkeypatch.delenv(name, raising=False)
    assert (settings.app_version(), settings.git_commit()) == ("dev", "local")
    monkeypatch.setenv("APP_VERSION", "1.2.3")
    monkeypatch.setenv("GIT_COMMIT", "0123456789abcdef")
    assert (settings.app_version(), settings.git_commit()) == ("1.2.3", "0123456")


def test_frontend_url_default(monkeypatch):
    monkeypatch.delenv("FRONTEND_URL", raising=False)
    assert settings.frontend_url() == "http://localhost:5173"


def test_mcp_server_path_defaults_to_the_sibling_folder_and_can_be_overridden(monkeypatch, tmp_path):
    monkeypatch.delenv("MCP_SERVER_PATH", raising=False)
    assert settings.mcp_server_path().parts[-2:] == ("gymhub-mcp", "server.py")
    monkeypatch.setenv("MCP_SERVER_PATH", str(tmp_path / "x.py"))
    assert settings.mcp_server_path() == Path(tmp_path / "x.py").resolve()


@pytest.mark.parametrize("env,expected", [
    ({"AI_URL": "http://new", "AI_SERVER_URL": "http://old"}, "http://new"),
    ({"AI_SERVER_URL": "http://old"}, "http://old"),
    ({"PORT": "9000"}, "http://localhost:9000"),
    ({}, "http://localhost:8001"),
])
def test_ai_url_for_the_mcp_process(monkeypatch, env, expected):
    for name in ("AI_URL", "AI_SERVER_URL", "PORT"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert settings.ai_url_for_mcp() == expected
