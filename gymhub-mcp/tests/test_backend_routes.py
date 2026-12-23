"""Tool paths must match the backend routes exactly (trailing slashes included).

FastAPI answers 307 when a route is called without its trailing slash and
``backend_client`` never follows redirects for POST/PUT/DELETE, so a wrong path on a
write tool fails in production while a path-only fake still returns 200.
"""

import ast
import pathlib

import httpx
import pytest

import backend_client
import write_tools
from conftest import BACKEND_ROUTES, _route_matches

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLIENT_METHODS = {"get": "GET", "post": "POST", "put": "PUT", "delete": "DELETE"}


def _tool_calls():
    """Yield (file, line, method, path) for each literal ``backend_client.<verb>(path, ...)``."""
    for name in ("read_tools.py", "write_tools.py"):
        tree = ast.parse((ROOT / name).read_text())
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "backend_client"
                    and node.func.attr in CLIENT_METHODS and node.args):
                continue
            arg = node.args[0]
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                path = arg.value
            elif isinstance(arg, ast.JoinedStr):
                path = "".join(p.value if isinstance(p, ast.Constant) else "x" for p in arg.values)
            else:
                continue
            yield name, node.lineno, CLIENT_METHODS[node.func.attr], path


def test_the_scan_finds_the_tool_calls():
    assert len(list(_tool_calls())) >= 40


@pytest.mark.parametrize("file,line,method,path", list(_tool_calls()))
def test_every_tool_path_is_a_backend_route(file, line, method, path):
    assert _route_matches(method, path), f"{file}:{line} calls {method} {path}, not a backend route"


def test_fake_rejects_a_route_the_backend_does_not_have(fake):
    with pytest.raises(AssertionError, match="no route"):
        fake.get("/does-not-exist")


def test_fake_answers_307_to_a_post_without_the_trailing_slash(fake):
    out = fake.post("/weight", json={"date": "2026-06-21", "weight_kg": 88.0})
    assert out == {"error": "backend HTTP 307", "detail": ""}


def test_fake_follows_the_redirect_of_a_get(fake):
    fake.set("/weight", [])
    assert fake.get("/weight") == []


def test_routes_table_has_trailing_slash_routes():
    assert ("POST", "/weight/") in BACKEND_ROUTES


def test_a_post_redirect_is_never_followed(monkeypatch):
    calls = []

    def fake_request(method, url, **kwargs):
        calls.append((method, url))
        return httpx.Response(307, headers={"location": url + "/"}, request=httpx.Request(method, url))

    monkeypatch.setattr(httpx, "request", fake_request)
    out = backend_client.post("/weight", json={"weight_kg": 80})
    assert out["error"] == "backend HTTP 307"
    assert len(calls) == 1


def test_log_weight_reports_a_redirect_as_an_error(monkeypatch):
    monkeypatch.setattr(backend_client, "post", lambda *a, **k: {"error": "backend HTTP 307", "detail": ""})
    out = write_tools.log_weight({"date": "2026-06-21", "weight_kg": 88.0}, "token")
    assert "error" in out
    assert out.get("ok") is not True


def test_log_weight_posts_to_the_slash_route(fake):
    fake.set("/weight/", {"id": "wl-1", "date": "2026-06-21", "weight_kg": 88.0})
    out = write_tools.log_weight({"date": "2026-06-21", "weight_kg": 88.0, "body_fat_pct": 18.5}, "token")
    assert out["ok"] is True
    assert fake.calls == [("POST", "/weight/", {"date": "2026-06-21", "weight_kg": 88.0, "body_fat_pct": 18.5})]
