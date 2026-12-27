"""Consent: what is refused, what is listed and what ends up in the request built for Gemini."""

import json
import re
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

import chat_context
import health_consent
from chat_prompt import system_prompt
from tests.test_chat_generate import FakeGemini, FakeSession, Turn, call, chunk, stack, text  # noqa: F401

# Values that must not reach Gemini without consent. Each is unique in a request.
SECRETS = ("torn rotator cuff", "431.7", "157", "83.25", "19.75")
TOOL_NAMES = ["get_workouts", "get_sleep_logs", "get_daily_health", "get_weight_logs", "get_memories",
              "save_memory"]
WORKOUTS_RESULT = json.dumps({"workouts": [{
    "title": "Push", "exercises": {"press": ["80 kg"]},
    "health": {"calories": 431.7, "heart_rate_avg": 157},
}], "total": 1})


@pytest.fixture
def session_tools(monkeypatch):
    async def list_tools(self):
        return SimpleNamespace(tools=[
            SimpleNamespace(name=n, description="d", inputSchema={}) for n in TOOL_NAMES
        ])

    original_init = FakeSession.__init__

    def init(self, read, write):
        original_init(self, read, write)
        self.results["get_workouts"] = WORKOUTS_RESULT

    monkeypatch.setattr(FakeSession, "list_tools", list_tools)
    monkeypatch.setattr(FakeSession, "__init__", init)


def _sensitive_context(backend):
    backend.memories = [{"id": "m1", "key": "injury", "value": "torn rotator cuff"}]
    return [
        {"role": "user", "content": "how am I doing?"},
        {"role": "assistant", "content": "You weigh 83.25 kg with 19.75 % body fat."},
    ]


def _everything_sent(gemini) -> str:
    """The system prompt, the tool declarations and every content of every request."""
    parts = [str(config.system_instruction) for _, _, config in gemini.requests]
    parts += [str(config.tools) for _, _, config in gemini.requests]
    parts += [str(content) for contents in gemini.contents for content in contents]
    return "\n".join(parts)


def _listed(gemini):
    return [d.name for d in gemini.requests[0][2].tools[0].function_declarations]


def _script():
    return FakeGemini([
        Turn(chunk(call("get_workouts"), call("get_sleep_logs"))),
        Turn(chunk(text("ok"))),
    ])


async def test_without_health_consent_no_health_tool_or_value_reaches_gemini(stack, session_tools):  # noqa: F811
    history = _sensitive_context(stack.backend)
    gemini = stack.install(_script())
    await stack.run(history=history, health=False)

    assert _listed(gemini) == ["get_workouts"]
    sent = _everything_sent(gemini)
    assert not [s for s in SECRETS if s in sent]
    # The training data still gets through, and the hidden tool was not run although the model named it.
    assert "80 kg" in sent and "how am I doing?" in sent
    assert [name for name, _ in FakeSession.instances[0].calls] == ["get_workouts"]
    assert "privacy settings" in gemini.requests[0][2].system_instruction


async def test_with_health_consent_everything_is_sent_as_before(stack, session_tools):  # noqa: F811
    history = _sensitive_context(stack.backend)
    gemini = stack.install(_script())
    await stack.run(history=history, health=True)

    assert _listed(gemini) == TOOL_NAMES
    assert not [s for s in SECRETS if s not in _everything_sent(gemini)]
    assert [name for name, _ in FakeSession.instances[0].calls] == ["get_workouts", "get_sleep_logs"]


async def _post_chat(async_client, test_user):
    return await async_client.post("/chat", json={"message": "hi"}, headers=test_user["headers"])


@pytest.mark.parametrize("consents", [None, {}, {"ai_chat": False, "ai_health_data": True}])
async def test_without_chat_consent_nothing_reaches_gemini(stack, async_client, test_user, consents):  # noqa: F811
    stack.backend.consents = consents
    gemini = stack.install(FakeGemini([]))
    response = await _post_chat(async_client, test_user)

    assert response.status_code == 403
    assert response.json() == {"detail": {"code": "consent_required", "purpose": "ai_chat"}}
    assert gemini.requests == []
    assert stack.backend.history == [] and stack.backend.usage_count == 0


async def test_the_endpoint_passes_the_missing_health_consent_on(stack, async_client, test_user, session_tools):  # noqa: F811
    stack.backend.consents = {"ai_chat": True, "ai_health_data": False}
    gemini = stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    response = await _post_chat(async_client, test_user)

    assert response.status_code == 200 and '"ok"' in response.text
    assert _listed(gemini) == ["get_workouts"]


@pytest.mark.parametrize("answer", [
    httpx.ConnectTimeout("slow"), None, [], {"consents": None}, {"consents": [{"purpose": "ai_chat"}]},
    {"consents": [{"purpose": "ai_chat", "granted": "true"}]},
])
def test_consents_that_cannot_be_read_count_as_not_granted(monkeypatch, answer):
    def get(path, token, params=None):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(chat_context.backend_client, "get", get)
    assert chat_context.load_consents("jwt") == frozenset()


def test_every_allow_listed_tool_exists_in_the_mcp_server():
    source = (Path(__file__).parents[2] / "gymhub-mcp" / "server.py").read_text()
    registered = set(re.findall(r"@_tool\(\w+\)\ndef (\w+)", source))
    assert health_consent.NON_HEALTH_TOOLS <= registered


def test_session_notes_are_withheld_without_health_consent_but_not_a_cards_own_notes():
    result = json.dumps({
        "workouts": [{"title": "Push", "notes": "knee pain"}],
        "card": {"kind": "weekly_plan", "data": {"notes": "Deload next week"}},
    })

    stripped = json.loads(health_consent.strip_health(result))

    assert stripped["workouts"] == [{"title": "Push"}]
    assert stripped["card"]["data"]["notes"] == "Deload next week"


@pytest.mark.parametrize("granted", [True, False])
async def test_the_sleep_chart_needs_the_health_consent(stack, monkeypatch, granted):  # noqa: F811
    monkeypatch.setenv("CHAT_CARDS_ENABLED", "true")
    card = {"kind": "chart", "version": 1, "data": {
        "chart_id": "sleep", "period_days": 14, "as_of": "2026-03-10",
        "points": [{"date": "2026-03-09", "duration_min": 431.7}],
    }}
    called = []

    async def list_tools(self):
        return SimpleNamespace(tools=[SimpleNamespace(name="show_chart", description="d", inputSchema={})])

    async def call_tool(self, name, args):
        called.append(args)
        text_ = json.dumps({"summary": "Sleep: 431.7", "card": card})
        return SimpleNamespace(content=[SimpleNamespace(text=text_)], isError=False)

    monkeypatch.setattr(FakeSession, "list_tools", list_tools)
    monkeypatch.setattr(FakeSession, "call_tool", call_tool)
    gemini = stack.install(FakeGemini([
        Turn(chunk(call("show_chart", {"chart_id": "sleep"}))), Turn(chunk(text("ok"))),
    ]))

    events = await stack.run(health=granted)

    cards = [e for e in events if e["type"] == "card"]
    assert ("chart_id sleep" in str(gemini.requests[0][2].system_instruction)) is granted
    assert bool(called) is granted and bool(cards) is granted
    assert ("431.7" in _everything_sent(gemini)) is granted


async def test_without_health_consent_the_other_charts_still_work():
    assert not health_consent.is_withheld("show_chart", {"chart_id": "weight_progress"})
    assert health_consent.is_withheld("show_chart", {"chart_id": "sleep"})
    assert health_consent.is_withheld("get_sleep_logs", {})


def test_the_prompt_offers_weight_progress_with_an_exercise_name():
    prompt = system_prompt("Ana", cards=True, health=False)
    assert "weight_progress" in prompt and "exercise_name" in prompt and "chart_id sleep" not in prompt
