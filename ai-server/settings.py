"""Every environment variable the AI server reads, in one place.

Each function reads the environment when it is called (not at import), so a deployment, a ``.env`` loaded by
``main`` and a test that sets a variable all see the value they set. Secrets stay out of the MCP subprocess:
see ``mcp_bridge.build_mcp_env``. ``auth.SECRET_KEY`` is the one read made at import on purpose, to refuse to start
without it.
"""

import os
from pathlib import Path

DEFAULT_BACKEND_URL = "http://localhost:8000"
DEFAULT_GEMINI_MODEL = "gemini-2.0-flash"
DEFAULT_FRONTEND_URL = "http://localhost:5173"
DEFAULT_PORT = "8001"


def backend_url() -> str:
    """Base URL of the GymHub backend, without a trailing slash."""
    return os.environ.get("BACKEND_URL", DEFAULT_BACKEND_URL).rstrip("/")


def gemini_api_key() -> str:
    return os.getenv("GEMINI_API_KEY", "")


def gemini_model() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)


def frontend_url() -> str:
    return os.getenv("FRONTEND_URL", DEFAULT_FRONTEND_URL)


def log_level() -> str:
    return os.getenv("LOG_LEVEL", "INFO").upper()


def app_version() -> str:
    return os.getenv("APP_VERSION") or "dev"


def git_commit() -> str:
    """Short commit of the running build (``local`` when unknown)."""
    return (os.getenv("GIT_COMMIT") or "local")[:7]


def chat_cards_enabled() -> bool:
    """Whether the chat may show cards (``CHAT_CARDS_ENABLED``, default off): the rollback switch of the feature."""
    return os.getenv("CHAT_CARDS_ENABLED", "").strip().lower() in ("1", "true", "yes", "on")


def mcp_server_path() -> Path:
    """The MCP server script the chat spawns (``MCP_SERVER_PATH``, else ``../gymhub-mcp/server.py``)."""
    default = Path(__file__).parent.parent / "gymhub-mcp" / "server.py"
    return Path(os.getenv("MCP_SERVER_PATH", str(default))).resolve()


def ai_url_for_mcp() -> str:
    """URL at which the MCP subprocess reaches this server: ``AI_URL``, else the deprecated ``AI_SERVER_URL``, else localhost."""
    return (
        os.getenv("AI_URL")
        or os.getenv("AI_SERVER_URL")  # deprecated name, kept for one release
        or f"http://localhost:{os.getenv('PORT', DEFAULT_PORT)}"
    )
