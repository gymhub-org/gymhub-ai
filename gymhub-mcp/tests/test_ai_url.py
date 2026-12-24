"""AI_URL resolution: new name, deprecated fallback, default."""

import settings
import write_tools


def test_ai_url_prefers_new_name(monkeypatch):
    monkeypatch.setenv("AI_URL", "http://new")
    monkeypatch.setenv("AI_SERVER_URL", "http://old")
    assert settings.ai_url() == "http://new"


def test_ai_url_falls_back_to_deprecated_name(monkeypatch):
    monkeypatch.delenv("AI_URL", raising=False)
    monkeypatch.setenv("AI_SERVER_URL", "http://old")
    assert settings.ai_url() == "http://old"


def test_ai_url_default(monkeypatch):
    monkeypatch.delenv("AI_URL", raising=False)
    monkeypatch.delenv("AI_SERVER_URL", raising=False)
    assert settings.ai_url() == "http://localhost:8001"


def test_save_memory_uses_ai_url(monkeypatch):
    monkeypatch.setenv("AI_URL", "http://ai-host")
    seen = {}

    class Resp:
        def raise_for_status(self):
            pass

        def json(self):
            return {"ok": True}

    def fake_post(url, **kwargs):
        seen["url"] = url
        return Resp()

    monkeypatch.setattr(write_tools.httpx, "post", fake_post)
    write_tools.save_memory({"key": "k", "value": "v"}, "tok")
    assert seen["url"] == "http://ai-host/chat/memory"
