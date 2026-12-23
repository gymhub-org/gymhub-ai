import os
import re
import sys

# Make the gymhub-mcp package modules importable (they are top-level scripts).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("BACKEND_URL", "http://test-backend")
os.environ.setdefault("GYMHUB_TOKEN", "test-token")

import pytest  # noqa: E402

import backend_client  # noqa: E402


# Backend routes the tools call, copied from the route decorators of gymhub-backend
# (``app/routers``). Trailing slashes matter: FastAPI redirects (307) when they differ.
# Phase 2 of the test audit replaces this table with the backend OpenAPI snapshot.
BACKEND_ROUTES = [
    ("GET", "/analytics/weight-progress"),
    ("GET", "/analytics/frequency"),
    ("GET", "/analytics/max-lifts"),
    ("GET", "/analytics/summary"),
    ("GET", "/analytics/workout-frequency"),
    ("GET", "/analytics/volume-trend"),
    ("GET", "/analytics/muscle-balance"),
    ("GET", "/analytics/session-durations"),
    ("GET", "/analytics/exercise-history/{id}"),
    ("GET", "/auth/me"),
    ("GET", "/exercises"),
    ("POST", "/exercises"),
    ("GET", "/exercises/{id}/media"),
    ("GET", "/muscles"),
    ("POST", "/exercise-requests"),
    ("GET", "/exercise-requests/my"),
    ("GET", "/health/daily"),
    ("GET", "/health/sleep"),
    ("GET", "/weight/"),
    ("POST", "/weight/"),
    ("DELETE", "/weight/{id}"),
    ("GET", "/workouts"),
    ("POST", "/workouts"),
    ("GET", "/workouts/cardio-pending"),
    ("POST", "/workouts/sync-cardio-to-calendar"),
    ("GET", "/workouts/{id}"),
    ("PUT", "/workouts/{id}"),
    ("POST", "/workouts/{id}/sync-health"),
]


def _route_matches(method: str, path: str) -> bool:
    for route_method, template in BACKEND_ROUTES:
        pattern = re.escape(template).replace(r"\{id\}", "[^/]+")
        if route_method == method and re.fullmatch(pattern, path):
            return True
    return False


def _toggle_slash(path: str) -> str:
    return path[:-1] if path.endswith("/") else path + "/"


class FakeBackend:
    """Records calls and answers like the real backend would, keyed by path.

    It is never more permissive than the backend: a call to a route the backend does
    not have raises, and a trailing-slash mismatch behaves like FastAPI + backend_client
    (307 for POST/PUT/DELETE, which the client never follows; GET follows the redirect).
    """

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []  # (method, path, body/params)
        self.responses: dict[str, object] = {}
        self._queues: dict[str, list] = {}
        self.default = []

    def set(self, path: str, response):
        self.responses[path] = response

    def set_queue(self, path: str, responses: list):
        """Queue responses for a path; sequential calls pop the next one."""
        self._queues[path] = list(responses)

    def _respond(self, path: str, method: str = "GET"):
        if not _route_matches(method, path):
            if _route_matches(method, _toggle_slash(path)):
                if method != "GET":
                    return {"error": "backend HTTP 307", "detail": ""}
            else:
                raise AssertionError(f"the backend has no route {method} {path}")
        if path in self._queues and self._queues[path]:
            return self._queues[path].pop(0)
        return self.responses.get(path, self.default)

    def get(self, path: str, params: dict | None = None, timeout: float = 30.0):
        self.calls.append(("GET", path, params))
        return self._respond(path, "GET")

    def post(self, path: str, json: dict | None = None, params: dict | None = None, timeout: float = 30.0):
        self.calls.append(("POST", path, json or params))
        return self._respond(path, "POST")

    def put(self, path: str, json: dict | None = None, timeout: float = 30.0):
        self.calls.append(("PUT", path, json))
        return self._respond(path, "PUT")

    def delete(self, path: str, timeout: float = 30.0):
        self.calls.append(("DELETE", path, None))
        return self._respond(path, "DELETE")

    def last_path(self):
        return self.calls[-1][1] if self.calls else None

    def params_for(self, path: str):
        """Return params from the first GET call matching path (backwards compat)."""
        for method, p, data in self.calls:
            if p == path and method == "GET":
                return data
        return None

    def calls_for(self, path: str, method: str = "GET"):
        return [(m, p, d) for m, p, d in self.calls if p == path and m == method]


@pytest.fixture
def fake(monkeypatch):
    fb = FakeBackend()
    monkeypatch.setattr(backend_client, "get", fb.get)
    monkeypatch.setattr(backend_client, "post", fb.post)
    monkeypatch.setattr(backend_client, "put", fb.put)
    monkeypatch.setattr(backend_client, "delete", fb.delete)
    return fb
