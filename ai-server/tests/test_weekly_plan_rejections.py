"""The plan tool as Gemini sees it, and what the chat does when a plan is rejected."""

import json
import logging
import sys
from types import SimpleNamespace

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from tests.test_chat_generate import FakeGemini, FakeSession, Turn, call, chunk, stack, text  # noqa: F401  (fixture)

import chat
from mcp_bridge import mcp_to_genai_tools

PLAN = "propose_weekly_plan"
REJECTED = json.dumps({"error": "day 1, exercise 1 'Secret name': bad", "reasons": ["missing_field", "Secret"]})


async def test_gemini_receives_the_fields_of_days_exercises_and_sets():
    params = StdioServerParameters(command=sys.executable, args=[str(chat.MCP_SERVER_PATH)])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = (await session.list_tools()).tools

    [tool] = mcp_to_genai_tools([t for t in tools if t.name == PLAN])
    day = tool.function_declarations[0].parameters.properties["days"].items
    exercise = day.properties["exercises"].items
    one_set = exercise.properties["sets"].items
    assert day.properties["weekday"].type == "INTEGER"
    assert exercise.properties["exercise_name"].type == "STRING"
    assert one_set.properties["weight_kg"].type == "NUMBER"
    assert one_set.properties["reps"].type == "INTEGER"


def _plan_turns(times: int, *last):
    return [Turn(chunk(call(PLAN, {"title": "w"}))) for _ in range(times)] + list(last)


def _rejecting(monkeypatch):
    async def call_tool(self, name, args):
        self.calls.append((name, args))
        return SimpleNamespace(content=[SimpleNamespace(text=REJECTED)])

    monkeypatch.setattr(FakeSession, "call_tool", call_tool)


async def test_a_rejection_logs_its_reason_codes_and_nothing_else(stack, monkeypatch, caplog):  # noqa: F811
    _rejecting(monkeypatch)
    stack.install(FakeGemini(_plan_turns(1, Turn(chunk(text("no"))))))

    with caplog.at_level(logging.INFO, logger="chat"):
        await stack.run()

    assert "propose_weekly_plan rejected: missing_field" in caplog.text
    assert "Secret" not in caplog.text


async def test_after_a_few_rejections_the_model_has_to_answer_in_words(stack, monkeypatch):  # noqa: F811
    _rejecting(monkeypatch)
    gemini = stack.install(FakeGemini(_plan_turns(chat.MAX_PLAN_REJECTIONS, Turn(chunk(text("I could not build it."))))))

    events = await stack.run()

    assert len(FakeSession.instances[0].calls) == chat.MAX_PLAN_REJECTIONS
    last_result = gemini.contents[-1][-1].parts[0].function_response.response["result"]
    assert "Explain to the user" in last_result
    assert {"type": "text", "text": "I could not build it."} in events


async def test_a_model_that_insists_gets_one_final_turn_without_tools(stack, monkeypatch):  # noqa: F811
    _rejecting(monkeypatch)
    gemini = stack.install(FakeGemini(_plan_turns(chat.MAX_PLAN_REJECTIONS + 1), fallback="It did not work."))

    events = await stack.run()

    assert len(FakeSession.instances[0].calls) == chat.MAX_PLAN_REJECTIONS
    assert gemini.fallback_calls == 1
    assert {"type": "text", "text": "It did not work."} in events
