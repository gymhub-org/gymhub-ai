"""Bridge to the MCP tool server: tool schemas as Gemini declarations, results as text, and the subprocess environment."""

import json
import os

from google.genai import types as genai_types
from mcp.types import CallToolResult

import settings
from auth import AuthUser


_JSON_TYPE_MAP = {
    "string": "STRING", "integer": "INTEGER", "number": "NUMBER",
    "boolean": "BOOLEAN", "array": "ARRAY", "object": "OBJECT",
}


def json_schema_to_genai(schema: dict) -> genai_types.Schema:
    t = _JSON_TYPE_MAP.get(schema.get("type", "string"), "STRING")
    kwargs: dict = {"type": t}
    if "description" in schema:
        kwargs["description"] = schema["description"]
    if t == "OBJECT" and "properties" in schema:
        kwargs["properties"] = {k: json_schema_to_genai(v) for k, v in schema["properties"].items()}
        if "required" in schema:
            kwargs["required"] = schema["required"]
    if t == "ARRAY" and "items" in schema:
        kwargs["items"] = json_schema_to_genai(schema["items"])
    return genai_types.Schema(**kwargs)


def mcp_to_genai_tools(mcp_tools: list) -> list[genai_types.ToolUnion]:
    declarations = []
    for t in mcp_tools:
        schema = t.inputSchema or {}
        declarations.append(genai_types.FunctionDeclaration(
            name=t.name,
            description=t.description or t.name,
            parameters=json_schema_to_genai(schema) if schema.get("properties") else None,
        ))
    return [genai_types.Tool(function_declarations=declarations)] if declarations else []


def _parsed(text: str):
    try:
        return json.loads(text)
    except ValueError:
        return text


def tool_result_text(result: CallToolResult) -> str:
    """Everything a tool answered, as one text for the model.

    A tool that returns a list gets one content block per item from FastMCP, so more than one block is
    put back together as a JSON array.
    """
    texts = [getattr(block, "text", "") for block in result.content]
    if len(texts) > 1:
        return json.dumps([_parsed(t) for t in texts], ensure_ascii=False)
    return texts[0] if texts else "{}"


# Variables the MCP subprocess may inherit besides the per-request ones. Anything
# not listed here (SECRET_KEY, GEMINI_API_KEY, deploy hooks...) never reaches it.
_MCP_INHERITED_ENV = (
    "PATH", "HOME", "LANG", "LC_ALL", "TZ", "TMPDIR",
    "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE",
    "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
    "SYSTEMROOT",
)


def build_mcp_env(user: AuthUser) -> dict[str, str]:
    """Explicit minimal environment for the MCP subprocess (no server secrets)."""
    env = {k: os.environ[k] for k in _MCP_INHERITED_ENV if k in os.environ}
    env.update({
        "GYMHUB_TOKEN": user.token,
        "BACKEND_URL": os.getenv("BACKEND_URL", settings.DEFAULT_BACKEND_URL),
        "AI_URL": settings.ai_url_for_mcp(),
    })
    return env
