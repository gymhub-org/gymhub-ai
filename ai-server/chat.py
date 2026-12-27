import asyncio
import json
import logging
import sys
import time
import weakref
from typing import AsyncIterator, cast

import httpx
from google import genai
from google.genai import types as genai_types
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import BaseModel

import backend_client
import card_events
import card_texts
import health_consent
import messages
import plan_guard
import settings
from auth import AuthUser, get_current_user
from chat_context import (
    get_usage as _get_usage,
    load_consents as _load_consents,
    load_history as _load_history,
    load_locale as _load_locale,  # noqa: F401  (the tests read it from here)
    load_profile_locale as _load_profile_locale,
    load_memories as _load_memories,
    load_recent_workouts as _load_recent_workouts,
    save_msg as _save_msg,
)
from chat_prompt import SUPPORTED_LOCALES, system_prompt as _system_prompt
from mcp_bridge import (
    build_mcp_env as _build_mcp_env,
    json_schema_to_genai as _json_schema_to_genai,  # noqa: F401  (kept importable from chat)
    mcp_to_genai_tools as _mcp_to_genai_tools,
    tool_result_text,
)
from tool_logging import mask_args, outcome

logger = logging.getLogger(__name__)
router = APIRouter()

MODEL = settings.gemini_model()
# Max model⇄tool round-trips before giving up. A complex question can chain
# many tool calls (one per metric), so this is intentionally generous: it must
# leave the model plenty of turns to gather data across many tools before
# writing its final answer. The no-tools fallback below still guarantees a
# reply if the cap is ever reached.
MAX_TOOL_ITERATIONS = 50
# Rejected plans in one request before the model has to explain the problem instead of retrying.
MAX_PLAN_REJECTIONS = 3
MCP_SERVER_PATH = settings.mcp_server_path()

_gemini_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _gemini_client
    if _gemini_client is None:
        _gemini_client = genai.Client(api_key=settings.gemini_api_key())
    return _gemini_client


# ---------------------------------------------------------------------------
# Exception unwrapper
# ---------------------------------------------------------------------------

def _unwrap_exc(exc: BaseException) -> str:
    """Recursively unwrap ExceptionGroup/BaseExceptionGroup to get the root message."""
    while hasattr(exc, "exceptions") and exc.exceptions:
        exc = exc.exceptions[0]
    return str(exc)


# ---------------------------------------------------------------------------
# Memory confirmation
# ---------------------------------------------------------------------------

def _memory_event(tool_name: str, result_text: str) -> dict | None:
    """The ``memory_pending`` event for a proposed memory, which only the user can store."""
    if tool_name != "save_memory":
        return None
    try:
        result = json.loads(result_text)
    except ValueError:
        return None
    if not isinstance(result, dict) or result.get("pending_confirmation") is not True:
        return None
    return {"type": "memory_pending", "memory": result.get("memory")}


# ---------------------------------------------------------------------------
# Rate limit: recording the user's message
# ---------------------------------------------------------------------------

def _record_user_message(token: str, message: str) -> None:
    """Persist the user's message; the backend counts it towards the rate limit.

    Unlike ``_save_msg`` this lets errors through: a message that could not be
    counted must not be answered, or the rate limit could be bypassed.
    """
    backend_client.post("/assistant/history", token, json={"role": "user", "content": message})


# One lock per user serializes "check the allowance, then count the message", so two
# parallel requests cannot both see the last free slot. It covers a single server
# process; across processes the backend must enforce the limit when it stores the
# message (it may answer 429 from ``POST /assistant/history``, handled in ``chat``).
_user_locks: "weakref.WeakValueDictionary[str, asyncio.Lock]" = weakref.WeakValueDictionary()


def _lock_for(user_id: str) -> asyncio.Lock:
    lock = _user_locks.get(user_id)
    if lock is None:
        lock = _user_locks[user_id] = asyncio.Lock()
    return lock


# ---------------------------------------------------------------------------
# Chat schemas
# ---------------------------------------------------------------------------

class ChatMessage(BaseModel):
    role: str
    content: str


# Size limits enforced by the backend (it answers 422 above them). Checked here first so
# the user gets a clear message and nothing is counted or sent for an oversized input.
MAX_MESSAGE_CHARS = 4000
MAX_MEMORY_KEY_CHARS = 100
MAX_MEMORY_VALUE_CHARS = 500


class ChatRequest(BaseModel):
    message: str


def _lang(request: Request, user: AuthUser) -> str:
    """The language of this request: the profile's, else ``Accept-Language``, else Spanish."""
    return messages.request_locale(request, user.locale)


# ---------------------------------------------------------------------------
# Streaming generator
# ---------------------------------------------------------------------------

async def _generate(
    message: str, user: AuthUser, http_request: Request, history: list[dict], health_allowed: bool = False
) -> AsyncIterator[str]:
    """Stream the answer. ``history`` excludes ``message``, already stored and counted by ``chat``.

    ``health_allowed`` is the user's ``ai_health_data`` consent; without it no health data is sent to Gemini.
    """
    locale = messages.request_locale(http_request, user.locale)
    try:
        memories = []
        if health_allowed:
            memories = await asyncio.to_thread(_load_memories, user.token)
        else:
            history = health_consent.history_without_health(history)
        recent_workouts = await asyncio.to_thread(_load_recent_workouts, user.token)
        profile_locale = await asyncio.to_thread(_load_profile_locale, user.token)
        supported = profile_locale if profile_locale in SUPPORTED_LOCALES else None
        # The profile language, else the request's: the answer and its errors follow it.
        locale = messages.pick_locale(supported, http_request.headers.get("accept-language"))

        mcp_env = _build_mcp_env(user)
        collector = card_events.CardCollector(
            settings.chat_cards_enabled(),
            card_texts.pick_locale(profile_locale, http_request.headers.get("accept-language")),
        )

        client = _get_client()

        async with stdio_client(StdioServerParameters(
            command=sys.executable,
            args=[str(MCP_SERVER_PATH)],
            env=mcp_env,
        )) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                tools_result = await session.list_tools()
                # While the switch is off the card tools do not exist for the model.
                listed = [
                    t for t in tools_result.tools
                    if (collector.enabled or t.name not in card_events.CARD_TOOLS)
                    and (health_allowed or t.name in health_consent.NON_HEALTH_TOOLS)
                ]
                listed_names = {t.name for t in listed}
                gemini_tools = _mcp_to_genai_tools(listed)

                config = genai_types.GenerateContentConfig(
                    system_instruction=_system_prompt(
                        user.name, memories, recent_workouts, locale,
                        cards=collector.enabled, health=health_allowed,
                    ),
                    tools=gemini_tools,
                    temperature=0.7,
                    max_output_tokens=2048,
                )

                contents: list[genai_types.Content] = [
                    genai_types.Content(
                        role="user" if h["role"] == "user" else "model",
                        parts=[genai_types.Part(text=h["content"])],
                    )
                    for h in history
                ]
                contents.append(genai_types.Content(
                    role="user",
                    parts=[genai_types.Part(text=message)],
                ))

                produced_text = False
                plan_rejections = 0
                gave_up = False
                for _ in range(MAX_TOOL_ITERATIONS):
                    # Stop cleanly if the client closed the SSE connection
                    # (chat panel closed, page reloaded or navigation). This
                    # avoids pushing further chunks to a dead connection, which
                    # uvicorn surfaces as a noisy ClientDisconnected error.
                    if await http_request.is_disconnected():
                        return
                    # Show activity immediately; text deltas clear it on the client.
                    yield 'data: {"type":"thinking"}\n\n'

                    text_buf = ""
                    fn_parts = []
                    stream = await client.aio.models.generate_content_stream(
                        model=MODEL,
                        contents=contents,
                        config=config,
                    )
                    async for chunk in stream:
                        if await http_request.is_disconnected():
                            return
                        if not chunk.candidates:
                            continue
                        # A blocked or cut-off candidate comes without content.
                        content = chunk.candidates[0].content
                        for part in ((content.parts if content else None) or []):
                            if part.function_call and part.function_call.name:
                                fn_parts.append(part)
                            elif part.text:
                                text_buf += part.text
                                # Stream each token chunk to the client progressively.
                                yield f"data: {json.dumps({'type': 'text', 'text': part.text})}\n\n"

                    if fn_parts:
                        # Tool-call turn: record the model's request, run the tools,
                        # feed the results back and loop again.
                        contents.append(genai_types.Content(role="model", parts=fn_parts))
                        fn_responses = []
                        for part in fn_parts:
                            function_call = cast(genai_types.FunctionCall, part.function_call)
                            fn_name = cast(str, function_call.name)
                            fn_args = dict(function_call.args or {})
                            logger.debug("🔧 tool call → %s args=%s", fn_name, mask_args(fn_args))
                            if collector.enabled:
                                code = card_events.status_code(fn_name)
                                yield f"data: {json.dumps({'type': 'status', 'code': code})}\n\n"
                            started = time.monotonic()
                            try:
                                if fn_name == plan_guard.PLAN_TOOL and plan_rejections >= MAX_PLAN_REJECTIONS:
                                    result_text = plan_guard.REFUSED
                                    gave_up = True
                                elif not health_allowed and (
                                    fn_name not in listed_names or health_consent.is_withheld(fn_name, fn_args)
                                ):
                                    # Not listed is not enough: the model can still name it.
                                    result_text = json.dumps({"error": f"The tool {fn_name} is not available"})
                                else:
                                    tool_result = await session.call_tool(fn_name, fn_args)
                                    result_text = tool_result_text(tool_result)
                                    if not health_allowed:
                                        result_text = health_consent.strip_health(result_text)
                                status = outcome(result_text)
                            except Exception as exc:
                                # Hand the failure to the model so it can tell the user; the
                                # loop (and its iteration cap) goes on. Cancellation is a
                                # BaseException and still propagates.
                                # The message of the exception may quote the arguments, so
                                # only its type is logged above DEBUG.
                                logger.error(
                                    "Tool %s failed for user %s: %s", fn_name, user.id, type(exc).__name__
                                )
                                logger.debug("Tool %s traceback", fn_name, exc_info=True)
                                status = "error"
                                result_text = json.dumps(
                                    {"error": f"The tool {fn_name} failed: {_unwrap_exc(exc)}"},
                                    ensure_ascii=False,
                                )
                            logger.info(
                                "🔧 tool %s %s in %d ms", fn_name, status, (time.monotonic() - started) * 1000
                            )
                            logger.debug("🔧 tool result ← %s: %s", fn_name, result_text)
                            if fn_name == plan_guard.PLAN_TOOL and status == "error" and not gave_up:
                                plan_rejections += 1
                                logger.info("%s rejected: %s", fn_name, plan_guard.reason_codes(result_text))
                                if plan_rejections == MAX_PLAN_REJECTIONS:
                                    result_text = plan_guard.with_stop_notice(result_text)
                                    config.tools = _mcp_to_genai_tools(
                                        [t for t in listed if t.name != plan_guard.PLAN_TOOL]
                                    )
                            result_text, card_event = collector.handle(fn_name, result_text)
                            if card_event:
                                yield f"data: {json.dumps(card_event, ensure_ascii=False)}\n\n"
                            memory_event = _memory_event(fn_name, result_text)
                            if memory_event:
                                yield f"data: {json.dumps(memory_event, ensure_ascii=False)}\n\n"
                            fn_responses.append(
                                genai_types.Part(
                                    function_response=genai_types.FunctionResponse(
                                        name=fn_name,
                                        response={"result": result_text},
                                    )
                                )
                            )
                        contents.append(genai_types.Content(role="user", parts=fn_responses))
                        if gave_up:
                            break  # the model insists: the final turn below runs without tools
                    else:
                        # Answer turn: the text was already streamed above. An empty turn
                        # is not an answer: leave ``produced_text`` False so the no-tools
                        # fallback below runs (and reports an error if it is empty too).
                        # A turn with cards but no text is still an answer: it is stored with the
                        # first card's summary as its text.
                        if text_buf.strip() or collector.cards:
                            await asyncio.to_thread(
                                _save_msg, user.token, "assistant",
                                text_buf if text_buf.strip() else collector.fallback_content(),
                                collector.cards or None,
                            )
                            produced_text = True
                        break

                if not produced_text:
                    # The model used up every tool round without writing an answer.
                    # Force one final turn WITHOUT tools so it summarizes the data
                    # it already gathered instead of failing outright.
                    try:
                        final_config = genai_types.GenerateContentConfig(
                            system_instruction=_system_prompt(
                                user.name, memories, recent_workouts, locale, health=health_allowed
                            ),
                            temperature=0.7,
                            max_output_tokens=2048,
                        )
                        contents.append(genai_types.Content(
                            role="user",
                            parts=[genai_types.Part(text=(
                                "Responde ahora al usuario con la información que ya has "
                                "recopilado. No llames a más herramientas."
                            ))],
                        ))
                        final = await asyncio.to_thread(
                            client.models.generate_content,
                            model=MODEL,
                            contents=contents,
                            config=final_config,
                        )
                        text = (final.text or "").strip()
                    except Exception:
                        text = ""

                    if text:
                        await asyncio.to_thread(
                            _save_msg, user.token, "assistant", text, collector.cards or None
                        )
                        yield f"data: {json.dumps({'type': 'text', 'text': text})}\n\n"
                    else:
                        yield f"data: {json.dumps({'type': 'error', **messages.fields('CHAT_NO_ANSWER', locale)})}\n\n"

    except BaseException as exc:
        # Let cancellation/shutdown propagate (e.g. client disconnect) instead
        # of swallowing it and trying to emit on a dead connection.
        if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise
        logger.exception("Error in _generate for user %s", user.id)
        # The raw exception is technical (and in English): it stays in the log.
        yield f"data: {json.dumps({'type': 'error', **messages.fields('CHAT_FAILED', locale)})}\n\n"

    yield 'data: {"type":"done"}\n\n'


# ---------------------------------------------------------------------------
# Endpoints — all persistence is delegated to the backend REST API
# ---------------------------------------------------------------------------

@router.get("/chat/memory")
async def get_memory_endpoint(user: AuthUser = Depends(get_current_user)):
    return await asyncio.to_thread(_load_memories, user.token)


@router.post("/chat/memory")
async def save_memory_endpoint(
    data: dict,
    request: Request,
    user: AuthUser = Depends(get_current_user),
):
    try:
        key, value = data["key"], data["value"]
    except KeyError:
        raise messages.ApiError(400, "MEMORY_FIELDS_REQUIRED", _lang(request, user))
    if isinstance(key, str) and len(key) > MAX_MEMORY_KEY_CHARS:
        raise messages.ApiError(422, "MEMORY_KEY_TOO_LONG", _lang(request, user), max=MAX_MEMORY_KEY_CHARS)
    if isinstance(value, str) and len(value) > MAX_MEMORY_VALUE_CHARS:
        raise messages.ApiError(422, "MEMORY_VALUE_TOO_LONG", _lang(request, user), max=MAX_MEMORY_VALUE_CHARS)
    try:
        return await asyncio.to_thread(
            backend_client.post, "/assistant/memory", user.token, {"key": key, "value": value},
        )
    except httpx.HTTPStatusError as exc:
        raise messages.ApiError(exc.response.status_code, "MEMORY_SAVE_FAILED", _lang(request, user))


@router.delete("/chat/memory/{memory_id}", status_code=204)
async def delete_memory_endpoint(
    memory_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
):
    try:
        await asyncio.to_thread(backend_client.delete, f"/assistant/memory/{memory_id}", user.token)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise messages.ApiError(404, "MEMORY_NOT_FOUND", _lang(request, user))
        raise messages.ApiError(exc.response.status_code, "MEMORY_DELETE_FAILED", _lang(request, user))


@router.get("/chat/usage")
async def chat_usage_endpoint(user: AuthUser = Depends(get_current_user)):
    usage = await asyncio.to_thread(_get_usage, user.token) or {}
    return {
        "used": usage.get("used", 0),
        "limit": usage.get("limit"),
        "reset_at": usage.get("reset_at"),
        "is_root": bool(usage.get("is_root")),
    }


@router.get("/chat/history")
async def chat_history_endpoint(user: AuthUser = Depends(get_current_user)):
    return await asyncio.to_thread(_load_history, user.token)


@router.delete("/chat/history")
async def clear_chat_history_endpoint(request: Request, user: AuthUser = Depends(get_current_user)):
    try:
        await asyncio.to_thread(backend_client.delete, "/assistant/history", user.token)
    except httpx.HTTPStatusError as exc:
        raise messages.ApiError(exc.response.status_code, "HISTORY_DELETE_FAILED", _lang(request, user))
    return {"cleared": True}


def _limit_reached(limit, lang: str) -> messages.ApiError:
    return messages.ApiError(429, "CHAT_LIMIT_REACHED", lang, limit=limit)


@router.post("/chat")
async def chat(
    request: ChatRequest,
    http_request: Request,
    user: AuthUser = Depends(get_current_user),
):
    lang = _lang(http_request, user)
    if not request.message.strip():
        raise messages.ApiError(422, "CHAT_MESSAGE_EMPTY", lang)
    if len(request.message) > MAX_MESSAGE_CHARS:
        raise messages.ApiError(422, "CHAT_MESSAGE_TOO_LONG", lang, max=MAX_MESSAGE_CHARS)

    if not settings.gemini_api_key():
        logger.error("AI assistant not configured: set GEMINI_API_KEY")
        raise messages.ApiError(503, "CHAT_NOT_CONFIGURED", lang)

    # Before the message is counted or anything is sent to Gemini.
    consents = await asyncio.to_thread(_load_consents, user.token)
    if health_consent.AI_CHAT not in consents:
        raise HTTPException(403, detail={"code": "consent_required", "purpose": health_consent.AI_CHAT})

    # Check the allowance and count the message under one lock, before streaming, so
    # the message is counted even if the stream later fails and parallel requests
    # cannot both take the last free slot.
    async with _lock_for(user.id):
        usage = await asyncio.to_thread(_get_usage, user.token)
        if usage is None:
            # Fail closed: if we cannot verify the allowance, do not let the request
            # bypass the rate limit.
            raise messages.ApiError(503, "CHAT_USAGE_UNVERIFIED", lang)
        limit = usage.get("limit")
        if not usage.get("is_root") and limit is not None and usage.get("used", 0) >= limit:
            raise _limit_reached(limit, lang)

        history = await asyncio.to_thread(_load_history, user.token)
        try:
            await asyncio.to_thread(_record_user_message, user.token, request.message)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise _limit_reached(limit, lang)
            if exc.response.status_code == 422:
                raise messages.ApiError(422, "CHAT_MESSAGE_INVALID", lang)
            logger.warning("Failed to count chat message: %s", exc)
            raise messages.ApiError(503, "CHAT_COUNT_FAILED", lang)
        except Exception as exc:
            logger.warning("Failed to count chat message: %s", exc)
            raise messages.ApiError(503, "CHAT_COUNT_FAILED", lang)

    return StreamingResponse(
        _generate(
            request.message, user, http_request, history,
            health_allowed=health_consent.AI_HEALTH_DATA in consents,
        ),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
