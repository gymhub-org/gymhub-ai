"""Every environment variable the MCP server reads, in one place (read when called, not at import).

The AI server starts this process with an explicit minimal environment (see ``ai-server/mcp_bridge.py``): the
user's token, the backend URL and the AI server URL. ``server.py`` reads the user id and token once at startup.
"""

import os

DEFAULT_BACKEND_URL = "http://localhost:8000"
DEFAULT_AI_URL = "http://localhost:8001"


def backend_url() -> str:
    """Base URL of the GymHub backend, without a trailing slash."""
    return os.environ.get("BACKEND_URL", DEFAULT_BACKEND_URL).rstrip("/")


def gymhub_token() -> str:
    """The end user's JWT the AI server injected."""
    return os.environ.get("GYMHUB_TOKEN", "")


def gymhub_user_id() -> str:
    return os.environ.get("GYMHUB_USER_ID", "")


def ai_url() -> str:
    """AI server base URL: ``AI_URL``, else the deprecated ``AI_SERVER_URL``, else the dev default."""
    return os.environ.get("AI_URL") or os.environ.get("AI_SERVER_URL") or DEFAULT_AI_URL
