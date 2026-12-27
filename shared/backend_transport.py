"""The HTTP transport to the GymHub backend, shared by the AI server and the MCP server.

It only sends the request. Each process keeps its own ``backend_client`` with its authentication and its
way of reporting errors (the AI server raises, the MCP server returns an error envelope).
"""

from urllib.parse import urljoin, urlparse

import httpx


def send(
    method: str,
    base_url: str,
    path: str,
    headers: dict,
    *,
    params: dict | None = None,
    json: dict | None = None,
    timeout: float,
) -> httpx.Response:
    """Send one request, following only a same-origin redirect of a GET (FastAPI's trailing-slash 307).

    No other method follows a redirect, and no redirect leaves the backend's scheme, host and port: the
    headers carry the user's token.
    """
    resp = httpx.request(
        method, f"{base_url}{path}", params=params, json=json, headers=headers,
        timeout=timeout, follow_redirects=False,
    )
    if method.upper() == "GET" and resp.status_code in (301, 302, 307, 308):
        base = urlparse(base_url)
        target_url = urljoin(base_url + "/", resp.headers.get("location", ""))
        target = urlparse(target_url)
        if target.scheme in ("http", "https") and (
            (target.scheme, target.hostname, target.port) == (base.scheme, base.hostname, base.port)
        ):
            resp = httpx.request("GET", target_url, headers=headers, timeout=timeout, follow_redirects=False)
    return resp
