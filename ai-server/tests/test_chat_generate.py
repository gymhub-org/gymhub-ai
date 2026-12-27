"""``_generate``: the Gemini <-> MCP tool loop, with a scripted Gemini and a fake MCP session.

Only the two outside systems are replaced (Gemini client, MCP stdio subprocess); the loop,
the SSE framing, the persistence through the backend fake and the error handling are real.
"""

import json
import logging
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session as connected_session

import chat
from auth import AuthUser

USER = AuthUser(id="user-1", name="Test User", token="jwt-1")


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

def text(value: str):
    return SimpleNamespace(text=value, function_call=None)


def call(name: str, args="__default__"):
    args = {"x": 1} if args == "__default__" else args
    return SimpleNamespace(text="", function_call=SimpleNamespace(name=name, args=args))


def chunk(*parts):
    return SimpleNamespace(candidates=[SimpleNamespace(content=SimpleNamespace(parts=list(parts)))])


class Turn:
    """One streamed Gemini answer: chunks, then optionally an exception."""

    def __init__(self, *chunks, then=None, at_start=None):
        self.chunks, self.then, self.at_start = chunks, then, at_start


class FakeGemini:
    def __init__(self, turns, fallback=None):
        self.turns = list(turns)
        self.requests = []  # (model, number of contents, config) per streamed turn
        self.contents = []  # snapshot of the conversation sent on each turn
        self.fallback = fallback
        self.fallback_calls = 0
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content_stream=self._stream))
        self.models = SimpleNamespace(generate_content=self._fallback)

    async def _stream(self, model, contents, config):
        self.requests.append((model, len(contents), config))
        self.contents.append(list(contents))
        turn = self.turns.pop(0)
        if turn.at_start:
            raise turn.at_start

        async def gen():
            for item in turn.chunks:
                yield item
            if turn.then:
                raise turn.then
        return gen()

    def _fallback(self, model, contents, config):
        self.fallback_calls += 1
        if isinstance(self.fallback, BaseException):
            raise self.fallback
        return SimpleNamespace(text=self.fallback)


class FakeSession:
    instances = []

    def __init__(self, read, write):
        self.calls = []
        self.results = {}  # tool name -> text, or an exception to raise
        FakeSession.instances.append(self)

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def initialize(self):
        pass

    async def list_tools(self):
        tool = SimpleNamespace(name="get_workouts", description="d",
                               inputSchema={"properties": {"days": {"type": "integer"}}})
        return SimpleNamespace(tools=[tool])

    async def call_tool(self, name, args):
        self.calls.append((name, args))
        result = self.results.get(name, '{"ok": true}')
        if isinstance(result, BaseException):
            raise result
        # A list stands for a tool that returns a list: FastMCP sends one content block per item.
        texts = result if isinstance(result, list) else [] if result is None else [result]
        return SimpleNamespace(content=[SimpleNamespace(text=t) for t in texts])


class FakeRequest:
    def __init__(self, disconnect_after=None, accept_language=None):
        self.headers = {"accept-language": accept_language} if accept_language else {}
        self.checks = 0
        self.disconnect_after = disconnect_after

    async def is_disconnected(self):
        self.checks += 1
        return self.disconnect_after is not None and self.checks > self.disconnect_after


@pytest.fixture
def stack(monkeypatch, fake_backend):
    """Patch the Gemini client and the MCP subprocess; returns a runner."""
    FakeSession.instances = []
    spawned = {}

    @asynccontextmanager
    async def fake_stdio(params):
        spawned["params"] = params
        yield "read", "write"

    monkeypatch.setattr(chat, "stdio_client", fake_stdio)
    monkeypatch.setattr(chat, "ClientSession", FakeSession)
    ns = SimpleNamespace(spawned=spawned, backend=fake_backend)

    def install(gemini):
        monkeypatch.setattr(chat, "_get_client", lambda: gemini)
        ns.gemini = gemini
        return gemini

    async def run(request=None, history=None, message="¿cómo voy?", health=True):
        events = []
        async for raw in chat._generate(
            message, USER, request or FakeRequest(), history or [], health_allowed=health
        ):
            assert raw.startswith("data: ") and raw.endswith("\n\n")
            events.append(json.loads(raw[len("data: "):]))
        return events

    ns.install, ns.run = install, run
    return ns


def kinds(events):
    return [e["type"] for e in events]


def assistant_messages(backend):
    return [m["content"] for m in backend.history if m["role"] == "assistant"]


# ---------------------------------------------------------------------------
# Happy paths
# ---------------------------------------------------------------------------

async def test_a_text_answer_streams_thinking_text_done_and_is_saved(stack):
    stack.install(FakeGemini([Turn(chunk(text("Hola ")), chunk(text("Ivan")))]))
    events = await stack.run()
    assert events == [{"type": "thinking"}, {"type": "text", "text": "Hola "},
                      {"type": "text", "text": "Ivan"}, {"type": "done"}]
    assert assistant_messages(stack.backend) == ["Hola Ivan"]


async def test_a_function_call_runs_the_tool_and_feeds_the_result_back(stack):
    gemini = stack.install(FakeGemini([
        Turn(chunk(call("get_workouts", {"days": 7}))),
        Turn(chunk(text("Entrenaste 3 veces"))),
    ]))
    events = await stack.run()
    assert kinds(events) == ["thinking", "thinking", "text", "done"]
    assert FakeSession.instances[0].calls == [("get_workouts", {"days": 7})]
    assert len(gemini.requests) == 2
    # The second turn carries the model's call and the tool's answer.
    sent = gemini.contents[1]
    assert sent[-2].role == "model" and sent[-2].parts[0].function_call.name == "get_workouts"
    response = sent[-1].parts[0].function_response
    assert (response.name, response.response) == ("get_workouts", {"result": '{"ok": true}'})
    assert assistant_messages(stack.backend) == ["Entrenaste 3 veces"]


async def test_history_and_the_new_message_open_the_conversation(stack):
    gemini = stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    history = [{"role": "user", "content": "antes"}, {"role": "assistant", "content": "vale"}]
    await stack.run(history=history, message="ahora")
    roles_and_texts = [(c.role, c.parts[0].text) for c in gemini.contents[0]]
    assert roles_and_texts == [("user", "antes"), ("model", "vale"), ("user", "ahora")]


async def test_the_mcp_subprocess_gets_the_user_token_and_no_server_secrets(stack, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini")
    monkeypatch.setenv("SECRET_KEY", "secret-jwt")
    stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    await stack.run()
    env = stack.spawned["params"].env
    assert env["GYMHUB_TOKEN"] == "jwt-1" and "GYMHUB_USER_ID" not in env
    assert "GEMINI_API_KEY" not in env and "SECRET_KEY" not in env


async def test_the_model_receives_the_tools_the_mcp_server_lists(stack):
    gemini = stack.install(FakeGemini([Turn(chunk(text("ok")))]))
    await stack.run()
    declarations = gemini.requests[0][2].tools[0].function_declarations
    assert [d.name for d in declarations] == ["get_workouts"]


async def test_parts_of_a_chunk_without_candidates_are_ignored(stack):
    stack.install(FakeGemini([Turn(SimpleNamespace(candidates=[]), chunk(text("ok")))]))
    assert kinds(await stack.run()) == ["thinking", "text", "done"]


# ---------------------------------------------------------------------------
# Tool loop cap and fallback
# ---------------------------------------------------------------------------

async def test_a_model_that_never_stops_calling_tools_gets_the_no_tools_fallback(stack, monkeypatch):
    monkeypatch.setattr(chat, "MAX_TOOL_ITERATIONS", 3)
    gemini = stack.install(FakeGemini([Turn(chunk(call("get_workouts")))] * 3, fallback="Resumen final"))
    events = await stack.run()
    assert len(gemini.requests) == 3 and gemini.fallback_calls == 1
    assert events[-2:] == [{"type": "text", "text": "Resumen final"}, {"type": "done"}]
    assert assistant_messages(stack.backend) == ["Resumen final"]
    assert len(FakeSession.instances[0].calls) == 3


async def test_when_the_fallback_also_fails_the_user_gets_an_error_then_done(stack, monkeypatch):
    monkeypatch.setattr(chat, "MAX_TOOL_ITERATIONS", 2)
    stack.install(FakeGemini([Turn(chunk(call("get_workouts")))] * 2, fallback=RuntimeError("quota")))
    events = await stack.run()
    assert kinds(events)[-2:] == ["error", "done"]
    assert assistant_messages(stack.backend) == []


async def test_an_empty_fallback_answer_is_an_error_not_an_empty_message(stack, monkeypatch):
    monkeypatch.setattr(chat, "MAX_TOOL_ITERATIONS", 1)
    stack.install(FakeGemini([Turn(chunk(call("get_workouts")))], fallback="   "))
    events = await stack.run()
    assert kinds(events)[-2:] == ["error", "done"]
    assert assistant_messages(stack.backend) == []


# ---------------------------------------------------------------------------
# Gemini failures
# ---------------------------------------------------------------------------

async def test_gemini_failing_at_the_first_chunk_is_an_error_then_done(stack):
    stack.install(FakeGemini([Turn(at_start=RuntimeError("503 overloaded"))]))
    events = await stack.run()
    assert events == [{"type": "thinking"}, {"type": "error", "message": "El asistente ha fallado. Inténtalo de nuevo.", "code": "CHAT_FAILED"}, {"type": "done"}]
    assert assistant_messages(stack.backend) == []


async def test_gemini_failing_mid_stream_keeps_the_partial_text_unsaved(stack):
    stack.install(FakeGemini([Turn(chunk(text("Entrenaste ")), then=TimeoutError("read timeout"))]))
    events = await stack.run()
    assert kinds(events) == ["thinking", "text", "error", "done"]
    assert events[2]["code"] == "CHAT_FAILED" and "timeout" not in events[2]["message"]
    assert assistant_messages(stack.backend) == []


async def test_an_exception_group_is_unwrapped_to_a_readable_message(stack):
    group = BaseExceptionGroup("unhandled errors in a TaskGroup", [ValueError("MCP server crashed")])
    stack.install(FakeGemini([Turn(at_start=group)]))
    events = await stack.run()
    assert events[-2]["code"] == "CHAT_FAILED" and "crashed" not in events[-2]["message"]


async def test_cancellation_is_not_swallowed(stack):
    import asyncio

    stack.install(FakeGemini([Turn(at_start=asyncio.CancelledError())]))
    with pytest.raises(asyncio.CancelledError):
        await stack.run()


# ---------------------------------------------------------------------------
# Odd model output
# ---------------------------------------------------------------------------

async def test_a_function_call_without_args_runs_the_tool_with_empty_args(stack):
    """Gemini sends ``args=None`` for a tool without parameters."""
    stack.install(FakeGemini([Turn(chunk(call("get_user_profile", args=None))), Turn(chunk(text("ok")))]))
    events = await stack.run()
    assert FakeSession.instances[0].calls == [("get_user_profile", {})]
    assert kinds(events) == ["thinking", "thinking", "text", "done"]


async def test_every_item_of_a_list_result_reaches_the_model(stack, monkeypatch):
    server = FastMCP("test")

    @server.tool()
    def get_workouts() -> list:
        return [{"title": "Legs"}, {"title": "Back"}]

    async def call_real_server(self, name, args):
        async with connected_session(server._mcp_server) as session:
            return await session.call_tool(name, args)

    monkeypatch.setattr(FakeSession, "call_tool", call_real_server)
    gemini = stack.install(FakeGemini([Turn(chunk(call("get_workouts"))), Turn(chunk(text("ok")))]))
    await stack.run()

    response = gemini.contents[1][-1].parts[0].function_response.response
    assert json.loads(response["result"]) == [{"title": "Legs"}, {"title": "Back"}]


async def test_an_empty_tool_result_is_sent_as_an_empty_object(stack, monkeypatch):
    async def empty(self, name, args):
        return SimpleNamespace(content=[])

    monkeypatch.setattr(FakeSession, "call_tool", empty)
    stack.install(FakeGemini([Turn(chunk(call("get_workouts"))), Turn(chunk(text("ok")))]))
    await stack.run()
    assert stack.gemini.contents[1][-1].parts[0].function_response.response == {"result": "{}"}


async def test_an_empty_model_turn_is_not_saved_and_the_user_gets_an_error(stack):
    stack.install(FakeGemini([Turn(chunk(text("")))], fallback=""))
    events = await stack.run()
    assert assistant_messages(stack.backend) == []
    assert events[-2:] == [
        {"type": "error", "message": "El asistente no pudo generar una respuesta. Inténtalo de nuevo.", "code": "CHAT_NO_ANSWER"},
        {"type": "done"}]


async def test_a_failing_tool_call_goes_back_to_the_model(stack, monkeypatch):
    async def boom(self, name, args):
        raise RuntimeError("MCP transport closed")

    monkeypatch.setattr(FakeSession, "call_tool", boom)
    stack.install(FakeGemini([Turn(chunk(call("get_workouts"))), Turn(chunk(text("No pude leer tus datos")))]))
    events = await stack.run()
    assert assistant_messages(stack.backend) == ["No pude leer tus datos"]
    assert kinds(events) == ["thinking", "thinking", "text", "done"]
    sent = stack.gemini.contents[1][-1].parts[0].function_response
    assert sent.name == "get_workouts"
    assert json.loads(sent.response["result"]) == {"error": "The tool get_workouts failed: MCP transport closed"}


# ---------------------------------------------------------------------------
# Client disconnect
# ---------------------------------------------------------------------------

async def test_a_client_gone_before_the_first_turn_gets_nothing_and_gemini_is_not_called(stack):
    gemini = stack.install(FakeGemini([Turn(chunk(text("never")))]))
    events = await stack.run(request=FakeRequest(disconnect_after=0))
    assert events == [] and gemini.requests == []
    assert assistant_messages(stack.backend) == []


async def test_a_client_gone_mid_stream_stops_without_done_or_saving(stack):
    stack.install(FakeGemini([Turn(chunk(text("a")), chunk(text("b")), chunk(text("c")))]))
    # 1st check before the turn, 2nd after the first chunk: gone.
    events = await stack.run(request=FakeRequest(disconnect_after=1))
    assert kinds(events) == ["thinking"]
    assert assistant_messages(stack.backend) == []


async def test_an_empty_model_turn_falls_back_to_a_no_tools_answer(stack):
    stack.install(FakeGemini([Turn(chunk(text("")))], fallback="Aquí tienes el resumen"))
    events = await stack.run()
    assert events[-2:] == [{"type": "text", "text": "Aquí tienes el resumen"}, {"type": "done"}]
    assert assistant_messages(stack.backend) == ["Aquí tienes el resumen"]


async def test_a_turn_with_only_whitespace_is_empty_too(stack):
    stack.install(FakeGemini([Turn(chunk(text("  \n")))], fallback=""))
    assert kinds(await stack.run())[-2:] == ["error", "done"]
    assert assistant_messages(stack.backend) == []


async def test_a_failing_tool_is_logged_and_the_loop_cap_still_applies(stack, monkeypatch, caplog):
    async def boom(self, name, args):
        raise RuntimeError("down")

    monkeypatch.setattr(FakeSession, "call_tool", boom)
    monkeypatch.setattr(chat, "MAX_TOOL_ITERATIONS", 2)
    caplog.set_level(logging.DEBUG)  # the error text of a tool is only logged at DEBUG
    gemini = stack.install(FakeGemini([Turn(chunk(call("get_workouts")))] * 2, fallback="Resumen"))
    events = await stack.run()
    assert len(gemini.requests) == 2 and gemini.fallback_calls == 1
    assert events[-1] == {"type": "done"} and "error" not in kinds(events)
    assert "get_workouts" in caplog.text and "down" in caplog.text


async def test_cancellation_inside_a_tool_call_is_not_swallowed(stack, monkeypatch):
    import asyncio

    async def cancelled(self, name, args):
        raise asyncio.CancelledError()

    monkeypatch.setattr(FakeSession, "call_tool", cancelled)
    stack.install(FakeGemini([Turn(chunk(call("get_workouts")))]))
    with pytest.raises(asyncio.CancelledError):
        await stack.run()


async def test_the_prompt_carries_the_language_of_the_profile(stack):
    stack.backend.user = {**stack.backend.user, "locale": "en"}
    gemini = stack.install(FakeGemini([Turn(chunk(text("Hi")))]))
    await stack.run()
    assert "Always answer in English" in gemini.requests[0][2].system_instruction


async def test_a_profile_without_locale_follows_accept_language(stack):
    gemini = stack.install(FakeGemini([Turn(chunk(text("Hi")))]))
    await stack.run(request=FakeRequest(accept_language="en-US,en;q=0.9"))
    assert "Always answer in English" in gemini.requests[0][2].system_instruction


async def test_stream_errors_are_in_the_language_of_the_request(stack):
    stack.install(FakeGemini([Turn(at_start=RuntimeError("503 overloaded"))]))
    events = await stack.run(request=FakeRequest(accept_language="en"))
    assert events[1] == {"type": "error", "message": "The assistant failed. Try again.", "code": "CHAT_FAILED"}


async def test_a_candidate_without_content_is_skipped(stack):
    """Gemini answers so when it blocks a turn or runs out of tokens before writing."""
    blocked = SimpleNamespace(candidates=[SimpleNamespace(content=None)])
    stack.install(FakeGemini([Turn(blocked, chunk(text("ok")))]))
    assert kinds(await stack.run()) == ["thinking", "text", "done"]
