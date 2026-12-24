import asyncio
import json
import logging
import os
import sys
import weakref
from pathlib import Path
from typing import AsyncIterator

import httpx
from google import genai
from google.genai import types as genai_types
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client
from pydantic import BaseModel

import backend_client
from auth import AuthUser, get_current_user
from chat_context import (
    get_usage as _get_usage,
    load_history as _load_history,
    load_locale as _load_locale,
    load_memories as _load_memories,
    load_recent_workouts as _load_recent_workouts,
    save_msg as _save_msg,
)
from chat_prompt import system_prompt as _system_prompt
from mcp_bridge import (
    build_mcp_env as _build_mcp_env,
    json_schema_to_genai as _json_schema_to_genai,  # noqa: F401  (kept importable from chat)
    mcp_to_genai_tools as _mcp_to_genai_tools,
)

logger = logging.getLogger(__name__)
router = APIRouter()

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
# Max model⇄tool round-trips before giving up. A complex question can chain
# many tool calls (one per metric), so this is intentionally generous: it must
# leave the model plenty of turns to gather data across many tools before
# writing its final answer. The no-tools fallback below still guarantees a
# reply if the cap is ever reached.
MAX_TOOL_ITERATIONS = 50
MCP_SERVER_PATH = Path(
    os.getenv("MCP_SERVER_PATH", str(Path(__file__).parent.parent / "gymhub-mcp" / "server.py"))
).resolve()

_gemini_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _gemini_client
    if _gemini_client is None:
        _gemini_client = genai.Client(api_key=os.getenv("GEMINI_API_KEY", ""))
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


# ---------------------------------------------------------------------------
# Streaming generator
# ---------------------------------------------------------------------------

async def _generate(
    message: str, user: AuthUser, http_request: Request, history: list[dict]
) -> AsyncIterator[str]:
    """Stream the answer. ``history`` excludes ``message``, already stored and counted by ``chat``."""
    try:
        memories = await asyncio.to_thread(_load_memories, user.token)
        recent_workouts = await asyncio.to_thread(_load_recent_workouts, user.token)
        locale = await asyncio.to_thread(_load_locale, user.token)

        mcp_env = _build_mcp_env(user)

        client = _get_client()

        async with stdio_client(StdioServerParameters(
            command=sys.executable,
            args=[str(MCP_SERVER_PATH)],
            env=mcp_env,
        )) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                tools_result = await session.list_tools()
                gemini_tools = _mcp_to_genai_tools(tools_result.tools)

                config = genai_types.GenerateContentConfig(
                    system_instruction=_system_prompt(user.name, memories, recent_workouts, locale),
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
                        for part in (chunk.candidates[0].content.parts or []):
                            if part.function_call and part.function_call.name:
                                fn_parts.append(part)
                            elif getattr(part, "text", ""):
                                text_buf += part.text
                                # Stream each token chunk to the client progressively.
                                yield f"data: {json.dumps({'type': 'text', 'text': part.text})}\n\n"

                    if fn_parts:
                        # Tool-call turn: record the model's request, run the tools,
                        # feed the results back and loop again.
                        contents.append(genai_types.Content(role="model", parts=fn_parts))
                        fn_responses = []
                        for part in fn_parts:
                            fn_name = part.function_call.name
                            fn_args = dict(part.function_call.args or {})
                            # Debug trace: which tool ran and with what arguments.
                            # The raw result can contain the user's health data, so
                            # it is logged only at DEBUG (set LOG_LEVEL=DEBUG to see
                            # the full payload); INFO keeps just the tool + args.
                            logger.info("🔧 tool call → %s args=%s", fn_name, fn_args)
                            try:
                                tool_result = await session.call_tool(fn_name, fn_args)
                                result_text = tool_result.content[0].text if tool_result.content else "{}"
                            except Exception as exc:
                                # Hand the failure to the model so it can tell the user; the
                                # loop (and its iteration cap) goes on. Cancellation is a
                                # BaseException and still propagates.
                                logger.exception("Tool %s failed for user %s", fn_name, user.id)
                                result_text = json.dumps(
                                    {"error": f"La herramienta {fn_name} falló: {_unwrap_exc(exc)}"},
                                    ensure_ascii=False,
                                )
                            logger.debug("🔧 tool result ← %s: %s", fn_name, result_text)
                            fn_responses.append(
                                genai_types.Part(
                                    function_response=genai_types.FunctionResponse(
                                        name=fn_name,
                                        response={"result": result_text},
                                    )
                                )
                            )
                        contents.append(genai_types.Content(role="user", parts=fn_responses))
                    else:
                        # Answer turn: the text was already streamed above. An empty turn
                        # is not an answer: leave ``produced_text`` False so the no-tools
                        # fallback below runs (and reports an error if it is empty too).
                        if text_buf.strip():
                            await asyncio.to_thread(_save_msg, user.token, "assistant", text_buf)
                            produced_text = True
                        break

                if not produced_text:
                    # The model used up every tool round without writing an answer.
                    # Force one final turn WITHOUT tools so it summarizes the data
                    # it already gathered instead of failing outright.
                    try:
                        final_config = genai_types.GenerateContentConfig(
                            system_instruction=_system_prompt(user.name, memories, recent_workouts, locale),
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
                        await asyncio.to_thread(_save_msg, user.token, "assistant", text)
                        yield f"data: {json.dumps({'type': 'text', 'text': text})}\n\n"
                    else:
                        yield f'data: {json.dumps({"type": "error", "message": "El asistente no pudo generar una respuesta. Inténtalo de nuevo."})}\n\n'

    except BaseException as exc:
        # Let cancellation/shutdown propagate (e.g. client disconnect) instead
        # of swallowing it and trying to emit on a dead connection.
        if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
            raise
        logger.exception("Error in _generate for user %s", user.id)
        yield f"data: {json.dumps({'type': 'error', 'message': _unwrap_exc(exc)})}\n\n"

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
    user: AuthUser = Depends(get_current_user),
):
    try:
        key, value = data["key"], data["value"]
    except KeyError:
        raise HTTPException(status_code=400, detail="key y value son obligatorios")
    if isinstance(key, str) and len(key) > MAX_MEMORY_KEY_CHARS:
        raise HTTPException(status_code=422, detail=f"key supera los {MAX_MEMORY_KEY_CHARS} caracteres")
    if isinstance(value, str) and len(value) > MAX_MEMORY_VALUE_CHARS:
        raise HTTPException(status_code=422, detail=f"value supera los {MAX_MEMORY_VALUE_CHARS} caracteres")
    try:
        return await asyncio.to_thread(
            backend_client.post, "/assistant/memory", user.token, {"key": key, "value": value},
        )
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail="Error al guardar memoria")


@router.delete("/chat/memory/{memory_id}", status_code=204)
async def delete_memory_endpoint(
    memory_id: str,
    user: AuthUser = Depends(get_current_user),
):
    try:
        await asyncio.to_thread(backend_client.delete, f"/assistant/memory/{memory_id}", user.token)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 404:
            raise HTTPException(status_code=404, detail="Memory not found")
        raise HTTPException(status_code=exc.response.status_code, detail="Error al borrar memoria")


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
async def clear_chat_history_endpoint(user: AuthUser = Depends(get_current_user)):
    try:
        await asyncio.to_thread(backend_client.delete, "/assistant/history", user.token)
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=exc.response.status_code, detail="Error al borrar historial")
    return {"cleared": True}


_COUNT_FAILED = "No se pudo registrar tu mensaje. Inténtalo de nuevo en unos segundos."


def _limit_reached(limit) -> HTTPException:
    return HTTPException(
        status_code=429,
        detail=f"Límite de {limit} consultas alcanzado. Vuelve a intentarlo más tarde.",
    )


@router.post("/chat")
async def chat(
    request: ChatRequest,
    http_request: Request,
    user: AuthUser = Depends(get_current_user),
):
    if not request.message.strip():
        raise HTTPException(status_code=422, detail="El mensaje no puede estar vacío")
    if len(request.message) > MAX_MESSAGE_CHARS:
        raise HTTPException(
            status_code=422, detail=f"El mensaje supera los {MAX_MESSAGE_CHARS} caracteres"
        )

    if not os.getenv("GEMINI_API_KEY"):
        raise HTTPException(status_code=503, detail="AI assistant not configured — set GEMINI_API_KEY")

    # Check the allowance and count the message under one lock, before streaming, so
    # the message is counted even if the stream later fails and parallel requests
    # cannot both take the last free slot.
    async with _lock_for(user.id):
        usage = await asyncio.to_thread(_get_usage, user.token)
        if usage is None:
            # Fail closed: if we cannot verify the allowance, do not let the request
            # bypass the rate limit.
            raise HTTPException(
                status_code=503,
                detail="No se pudo verificar el límite de uso. Inténtalo de nuevo en unos segundos.",
            )
        limit = usage.get("limit")
        if not usage.get("is_root") and limit is not None and usage.get("used", 0) >= limit:
            raise _limit_reached(limit)

        history = await asyncio.to_thread(_load_history, user.token)
        try:
            await asyncio.to_thread(_record_user_message, user.token, request.message)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 429:
                raise _limit_reached(limit)
            if exc.response.status_code == 422:
                raise HTTPException(status_code=422, detail="El mensaje no es válido")
            logger.warning("Failed to count chat message: %s", exc)
            raise HTTPException(status_code=503, detail=_COUNT_FAILED)
        except Exception as exc:
            logger.warning("Failed to count chat message: %s", exc)
            raise HTTPException(status_code=503, detail=_COUNT_FAILED)

    return StreamingResponse(
        _generate(request.message, user, http_request, history),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
