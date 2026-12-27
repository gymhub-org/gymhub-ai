"""Tests for chat.py helpers and the cheap /chat guard branches."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

import chat


# --------------------------------------------------------------------------
# Pure helpers
# --------------------------------------------------------------------------

def test_unwrap_exc_unwraps_group():
    inner = ValueError("root cause")
    group = SimpleNamespace(exceptions=[inner])
    assert chat._unwrap_exc(group) == "root cause"


def test_unwrap_exc_plain():
    assert chat._unwrap_exc(RuntimeError("boom")) == "boom"


def test_json_schema_to_genai_object_and_array():
    schema = {
        "type": "object",
        "properties": {
            "days": {"type": "integer", "description": "n days"},
            "names": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["days"],
    }
    out = chat._json_schema_to_genai(schema)
    assert out.type == "OBJECT"
    assert "days" in out.properties
    assert out.properties["names"].type == "ARRAY"


def test_mcp_to_genai_tools_builds_declaration():
    tool = SimpleNamespace(
        name="get_workouts",
        description="lista entrenos",
        inputSchema={"type": "object", "properties": {"days": {"type": "integer"}}},
    )
    tools = chat._mcp_to_genai_tools([tool])
    assert len(tools) == 1
    assert tools[0].function_declarations[0].name == "get_workouts"


def test_mcp_to_genai_tools_empty():
    assert chat._mcp_to_genai_tools([]) == []


def test_system_prompt_includes_memories_and_workouts():
    prompt = chat._system_prompt(
        "Iván",
        memories=[{"key": "objetivo", "value": "ganar masa"}],
        recent_workouts=[{"date": "2026-06-01", "title": "Pecho", "exercises": {"Press": ["80 kg"]}}],
    )
    assert "Iván" in prompt
    assert "objetivo" in prompt
    assert "Pecho" in prompt


def test_system_prompt_mentions_google_health_and_reconnect():
    prompt = chat._system_prompt("Iván", memories=[], recent_workouts=[])
    assert "Google Health" in prompt
    assert "reconnect_required" in prompt
    assert "Fitbit" not in prompt


# --------------------------------------------------------------------------
# Backend-delegating helpers (use the fake backend fixture)
# --------------------------------------------------------------------------

def test_load_history_helper(fake_backend):
    fake_backend.history = [{"role": "user", "content": "hola"}]
    assert chat._load_history("tok") == [{"role": "user", "content": "hola"}]


def test_get_usage_helper(fake_backend):
    fake_backend.usage_count = 3
    assert chat._get_usage("tok")["used"] == 3


def _days_from_now(days: int) -> str:
    moment = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=days)
    return moment.isoformat(timespec="seconds")


def test_planned_sessions_do_not_hide_the_last_workout(fake_backend):
    planned = [{"start_time": _days_from_now(n), "title": f"Planned {n}"} for n in range(1, 6)]
    done = {"start_time": _days_from_now(-1), "title": "Done", "exercise_sets": [{"is_completed": True}]}
    fake_backend.workouts = planned + [done]

    assert [w["title"] for w in chat._load_recent_workouts("tok")] == ["Done"]


@pytest.mark.parametrize("stored, label", [
    ({"reps": 8, "weight_kg": 80.0, "value": "80", "measurement": "kg"}, "8 reps, 80 kg"),
    ({"reps": 12}, "12 reps"),
    ({"duration_s": 90.0}, "90 s"),
    ({"duration_s": 600.0, "distance_m": 2000.0}, "600 s, 2000 m"),
    ({"value": "100", "measurement": "kg"}, "100 kg"),
])
def test_recent_sets_are_built_from_their_typed_fields(fake_backend, stored, label):
    fake_backend.workouts = [{
        "start_time": _days_from_now(-1),
        "title": "Done",
        "exercise_sets": [{"exercise": {"name": "Row"}, "is_completed": True, **stored}],
    }]

    assert chat._load_recent_workouts("tok")[0]["exercises"] == {"Row": [label]}


def _session(title, days_ago=1, sets=(), **extra):
    return {"start_time": _days_from_now(-days_ago), "title": title, "exercise_sets": list(sets), **extra}


def _row(done=False, **fields):
    return {"exercise": {"name": "Row"}, "is_completed": done, **fields}


@pytest.mark.parametrize("workout, was_done", [
    (_session("planned", sets=[_row(reps=8, weight_kg=80.0)]), False),
    (_session("planned cardio", sets=[_row(distance_m=5000.0)]), False),
    (_session("planned hold", sets=[_row(duration_s=60.0)]), False),
    (_session("no sets"), False),
    (_session("one set ticked", sets=[_row(reps=8), _row(done=True, reps=8)]), True),
    # Rows written before sets had their own fields were never ticked: they are real history.
    (_session("old weight only", sets=[_row(weight_kg=80.0, value="80", measurement="kg")]), True),
    (_session("old text value", sets=[_row(value="PB", measurement="kg")]), True),
    (_session("tracked by the watch", health_data={"duration_ms": 1_800_000}), True),
], ids=lambda v: v["title"] if isinstance(v, dict) else "")
def test_only_sessions_that_were_done_reach_the_recent_workouts(fake_backend, workout, was_done):
    fake_backend.workouts = [workout]

    assert [w["title"] for w in chat._load_recent_workouts("tok")] == ([workout["title"]] if was_done else [])


def test_missed_sessions_do_not_take_the_places_of_done_ones(fake_backend):
    missed = [_session(f"missed {n}", days_ago=n, sets=[_row(reps=8)]) for n in range(1, 6)]
    fake_backend.workouts = missed + [_session("done", days_ago=6, sets=[_row(done=True, reps=8)])]

    assert [w["title"] for w in chat._load_recent_workouts("tok")] == ["done"]


def test_load_recent_workouts_helper(fake_backend):
    fake_backend.workouts = [
        {
            "start_time": _days_from_now(-1),
            "title": "Pierna",
            "exercise_sets": [
                {"exercise": {"name": "Sentadilla"}, "value": "100", "measurement": "kg"}
            ],
        }
    ]
    out = chat._load_recent_workouts("tok")
    assert out[0]["title"] == "Pierna"
    assert out[0]["exercises"]["Sentadilla"] == ["100 kg"]


# --------------------------------------------------------------------------
# /chat guard branches
# --------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_chat_empty_message_rejected(async_client, test_user):
    resp = await async_client.post("/chat", headers=test_user["headers"], json={"message": "   "})
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_chat_rate_limit_429(async_client, test_user, fake_backend):
    fake_backend.usage_count = 5  # at the limit for a standard user
    resp = await async_client.post("/chat", headers=test_user["headers"], json={"message": "hola"})
    assert resp.status_code == 429


@pytest.mark.asyncio
async def test_chat_no_gemini_key_503(async_client, test_user, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    resp = await async_client.post("/chat", headers=test_user["headers"], json={"message": "hola"})
    assert resp.status_code == 503


# --------------------------------------------------------------------------
# MCP subprocess environment (A-01)
# --------------------------------------------------------------------------

def test_mcp_env_does_not_leak_server_secrets(monkeypatch):
    monkeypatch.setenv("SECRET_KEY", "super-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret")
    monkeypatch.setenv("DOKPLOY_WEBHOOK_URL", "https://example.test/hook")
    user = SimpleNamespace(id="user-1", token="jwt-token")

    env = chat._build_mcp_env(user)

    assert "SECRET_KEY" not in env
    assert "GEMINI_API_KEY" not in env
    assert "DOKPLOY_WEBHOOK_URL" not in env
    assert "super-secret" not in env.values()
    assert "gemini-secret" not in env.values()


def test_mcp_env_has_what_the_mcp_server_needs(monkeypatch):
    monkeypatch.setenv("BACKEND_URL", "http://backend:8000")
    monkeypatch.setenv("AI_URL", "http://ai:8001")
    monkeypatch.setenv("PATH", "/usr/bin")
    user = SimpleNamespace(id="user-1", token="jwt-token")

    env = chat._build_mcp_env(user)

    assert "GYMHUB_USER_ID" not in env  # no tool reads it: the token already identifies the user
    assert env["GYMHUB_TOKEN"] == "jwt-token"
    assert env["BACKEND_URL"] == "http://backend:8000"
    assert env["AI_URL"] == "http://ai:8001"
    assert env["PATH"] == "/usr/bin"


def test_system_prompt_skips_memories_without_key_or_value():
    prompt = chat._system_prompt(
        "Ana",
        memories=[{"key": "solo_clave"}, {"value": "sin clave"}, {"key": "lesion", "value": "rodilla"}],
    )
    assert "- lesion: rodilla" in prompt
    assert "solo_clave" not in prompt
    assert "sin clave" not in prompt


# ---------------------------------------------------------------------------
# Answer language (profile locale)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("locale,language", [("en", "English"), ("es", "Spanish")])
def test_system_prompt_tells_the_model_to_answer_in_the_profile_language(locale, language):
    prompt = chat._system_prompt("Ana", locale=locale)
    assert f"Always answer in {language}" in prompt
    assert "unless the user writes to you in another language" in prompt


def test_the_prompt_does_not_force_spanish_on_an_english_user():
    prompt = chat._system_prompt("Ana", locale="en", memories=[{"key": "goal", "value": "x"}])
    for spanish in ("Responde", "Eres GymChat", "entrenamientos", "de %B"):
        assert spanish not in prompt
    assert "That is outside my area" in prompt and "Eso queda fuera" not in prompt


@pytest.mark.parametrize("locale", [None, "", "fr"])
def test_system_prompt_without_a_supported_locale_keeps_the_default_rule(locale):
    prompt = chat._system_prompt("Ana", locale=locale)
    assert "Always answer in" not in prompt
    assert "Answer in the user's language" in prompt


def test_the_out_of_scope_answer_follows_the_language_too():
    assert "Eso queda fuera de mi área" in chat._system_prompt("Ana", locale="es")
    assert "That is outside my area" in chat._system_prompt("Ana", locale="en")


def test_load_locale_reads_the_profile(fake_backend):
    fake_backend.user = {**fake_backend.user, "locale": "en"}
    assert chat._load_locale("tok") == "en"


@pytest.mark.parametrize("stored", [None, "fr", 5])
def test_load_locale_ignores_a_missing_or_unsupported_locale(fake_backend, stored):
    fake_backend.user = {**fake_backend.user, "locale": stored}
    assert chat._load_locale("tok") is None


def test_load_locale_survives_a_backend_error(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("down")
    monkeypatch.setattr(chat.backend_client, "get", boom)
    assert chat._load_locale("tok") is None


def test_the_prompt_teaches_show_chart_only_when_cards_are_on():
    off = chat._system_prompt("Ana")
    on = chat._system_prompt("Ana", cards=True)
    assert "show_chart" not in off
    assert "show_chart" in on
    # The chart is already on screen: the text comments it, and the model never writes the numbers.
    assert "already on screen" in on and "title" in on and "alt" in on
