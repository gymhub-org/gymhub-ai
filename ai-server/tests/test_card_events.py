# ruff: noqa: F811  (the ``stack`` fixture is shared from test_chat_generate)
"""Tool results that carry a card become ``card`` events; the model never gets the payload."""

import json

import pytest
from types import SimpleNamespace

import card_events
import settings
from .test_cards import PR
from .test_chat_generate import FakeGemini, FakeSession, Turn, call, chunk, kinds, stack, text  # noqa: F401


def card_result(card=PR, summary="Bench PR: 85 kg."):
    return json.dumps({"summary": summary, "card": card})


@pytest.fixture(autouse=True)
def prime(stack, monkeypatch):
    """Make the fake MCP session list ``show_pr`` and answer the tools registered in ``results``."""
    results = {}
    original_init = FakeSession.__init__

    def init(self, read, write):
        original_init(self, read, write)
        self.results.update(results)

    async def list_tools(self):
        tools = [SimpleNamespace(name=n, description="d", inputSchema={"properties": {}})
                 for n in ("get_workouts", "show_pr")]
        return SimpleNamespace(tools=tools)

    monkeypatch.setattr(FakeSession, "__init__", init)
    monkeypatch.setattr(FakeSession, "list_tools", list_tools)
    return results


@pytest.fixture
def cards_on(monkeypatch):
    monkeypatch.setenv("CHAT_CARDS_ENABLED", "true")


def posted_cards(backend):
    return [m.get("cards") for m in backend.history if m["role"] == "assistant"]


async def test_a_card_tool_yields_status_then_card_then_text_then_done_in_order(stack, prime, cards_on):
    stack.install(FakeGemini([Turn(chunk(call("show_pr", {"exercise_name": "bench"}))),
                              Turn(chunk(text("New PR!")))]))
    prime["show_pr"] = card_result()
    events = await stack.run()
    assert kinds(events) == ["thinking", "status", "card", "thinking", "text", "done"]
    card = events[2]["card"]
    assert card["kind"] == "pr" and card["version"] == 1 and card["data"] == PR["data"]
    assert len(card["id"]) == 36 and card["created_at"]
    assert events[1]["code"] == "reading_data"


async def test_the_model_gets_a_summary_and_no_payload(stack, prime, cards_on):
    gemini = stack.install(FakeGemini([Turn(chunk(call("show_pr"))), Turn(chunk(text("ok")))]))
    prime["show_pr"] = card_result()
    await stack.run()
    response = gemini.contents[1][-1].parts[0].function_response.response
    sent = json.loads(response["result"])
    assert sent == {"summary": "Bench PR: 85 kg.", "card_shown": True, "card_kind": "pr"}
    assert "85.0" not in response["result"]


async def test_the_assistant_message_is_saved_with_its_cards(stack, prime, cards_on):
    stack.install(FakeGemini([Turn(chunk(call("show_pr"))), Turn(chunk(text("New PR!")))]))
    prime["show_pr"] = card_result()
    events = await stack.run()
    saved = posted_cards(stack.backend)
    assert saved == [[events[2]["card"]]]


async def test_without_text_the_content_falls_back_to_the_card_summary(stack, prime, cards_on):
    stack.install(FakeGemini([Turn(chunk(call("show_pr"))), Turn(chunk(text("   ")))]))
    prime["show_pr"] = card_result()
    await stack.run()
    assert [m["content"] for m in stack.backend.history if m["role"] == "assistant"] == ["Bench PR: 85 kg."]


async def test_an_invalid_card_is_dropped_and_the_model_is_told(stack, prime, cards_on, caplog):
    gemini = stack.install(FakeGemini([Turn(chunk(call("show_pr"))), Turn(chunk(text("In text.")))]))
    prime["show_pr"] = card_result({"kind": "html", "version": 1, "data": {"x": "SECRET-DATA"}})
    events = await stack.run()
    assert "card" not in kinds(events)
    sent = json.loads(gemini.contents[1][-1].parts[0].function_response.response["result"])
    assert sent == {"summary": "Bench PR: 85 kg.", "card_shown": False}
    assert posted_cards(stack.backend) == [None]
    assert "SECRET-DATA" not in caplog.text and "show_pr" in caplog.text


async def test_at_most_four_cards_per_turn(stack, prime, cards_on):
    calls = [call("show_pr") for _ in range(5)]
    stack.install(FakeGemini([Turn(chunk(*calls)), Turn(chunk(text("done")))]))
    prime["show_pr"] = card_result()
    events = await stack.run()
    assert kinds(events).count("card") == 4
    assert len(posted_cards(stack.backend)[0]) == 4


async def test_a_plain_tool_result_passes_through_unchanged(stack, prime, cards_on):
    gemini = stack.install(FakeGemini([Turn(chunk(call("get_workouts"))), Turn(chunk(text("ok")))]))
    events = await stack.run()
    assert gemini.contents[1][-1].parts[0].function_response.response == {"result": '{"ok": true}'}
    assert kinds(events) == ["thinking", "status", "thinking", "text", "done"]


async def test_the_switch_off_emits_no_card_or_status_and_hides_card_tools(stack, prime, monkeypatch):
    monkeypatch.delenv("CHAT_CARDS_ENABLED", raising=False)
    gemini = stack.install(FakeGemini([Turn(chunk(call("show_pr"))), Turn(chunk(text("ok")))]))
    prime["show_pr"] = card_result()
    events = await stack.run()
    assert set(kinds(events)) <= {"thinking", "text", "done"}
    assert posted_cards(stack.backend) == [None]
    declared = [d.name for t in gemini.requests[0][2].tools for d in t.function_declarations]
    assert not set(declared) & card_events.CARD_TOOLS


async def test_the_history_sent_to_the_model_is_text_only(stack, prime, cards_on):
    gemini = stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    history = [{"role": "assistant", "content": "look", "cards": [PR]}]
    await stack.run(history=history)
    first = gemini.contents[0][0]
    assert [p.text for p in first.parts] == ["look"] and len(first.parts) == 1


def test_the_switch_defaults_to_off(monkeypatch):
    monkeypatch.delenv("CHAT_CARDS_ENABLED", raising=False)
    assert settings.chat_cards_enabled() is False
    monkeypatch.setenv("CHAT_CARDS_ENABLED", "true")
    assert settings.chat_cards_enabled() is True


async def test_the_model_is_taught_the_card_tools_only_when_the_switch_is_on(stack, monkeypatch):
    monkeypatch.setenv("CHAT_CARDS_ENABLED", "true")
    gemini = stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    await stack.run()
    assert "show_chart" in gemini.requests[0][2].system_instruction

    monkeypatch.delenv("CHAT_CARDS_ENABLED")
    gemini = stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    await stack.run()
    assert "show_chart" not in gemini.requests[0][2].system_instruction
