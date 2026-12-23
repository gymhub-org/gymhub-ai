import copy
import os
import sys

# Make the gymhub-mcp package modules importable (they are top-level scripts).
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ.setdefault("BACKEND_URL", "http://test-backend")
os.environ.setdefault("GYMHUB_TOKEN", "test-token")

import pytest  # noqa: E402

import backend_client  # noqa: E402
from contract_support import CONTRACT, STATS, ContractViolation, is_error_envelope  # noqa: E402


def _toggle_slash(path: str) -> str:
    return path[:-1] if path.endswith("/") else path + "/"


class FakeBackend:
    """Records calls and answers like the real backend, as described by the OpenAPI snapshot.

    Every call is checked against ``contract_support.CONTRACT`` before it is answered: the
    route (method + exact path, trailing slash included), the query params and the JSON
    body. Every fixture is checked on the way out: unknown or mistyped fields fail, and the
    required fields a test does not mention are filled with schema-valid samples. Anything
    that breaks the contract raises ``ContractViolation`` (a ``BaseException``, so the tools'
    ``except Exception`` cannot swallow it) and is also recorded in ``violations``.

    A path the test did not set answers the smallest valid response of the route (an empty
    list for list routes). A trailing-slash mismatch behaves like FastAPI + backend_client:
    307 for POST/PUT/DELETE, which the client never follows; GET follows the redirect.
    """

    def __init__(self):
        self.calls: list[tuple[str, str, dict | None]] = []  # (method, path, body/params)
        self.responses: dict[str, object] = {}
        self._queues: dict[str, list] = {}
        self.violations: list[str] = []

    def set(self, path: str, response):
        self.responses[path] = response

    def set_queue(self, path: str, responses: list):
        """Queue responses for a path; sequential calls pop the next one."""
        self._queues[path] = list(responses)

    def _fail(self, message: str):
        self.violations.append(message)
        raise ContractViolation(message)

    def _respond(self, path: str, method: str, params: dict | None, body):
        op = CONTRACT.find(method, path)
        if op is None:
            toggled = CONTRACT.find(method, _toggle_slash(path))
            if toggled is None:
                self._fail(f"the backend has no route {method} {path}")
            if method != "GET":
                return {"error": "backend HTTP 307", "detail": ""}
            op = toggled  # the client follows the redirect of a GET (same query is not re-sent)
            params = None
        try:
            op.check_request(params, body)
            if path in self._queues and self._queues[path]:
                raw = self._queues[path].pop(0)
            elif path in self.responses:
                raw = self.responses[path]
            else:
                answer = op.default_response()
                op.check_response(answer)
                return answer
            schema = op.response_schema()
            if schema is None or is_error_envelope(raw):
                answer = copy.deepcopy(raw)
            else:
                answer = op.complete(schema, raw)
            op.check_response(answer)
            return answer
        except ContractViolation as exc:
            self.violations.append(str(exc))
            raise

    def get(self, path: str, params: dict | None = None, timeout: float = 30.0):
        self.calls.append(("GET", path, params))
        return self._respond(path, "GET", params, None)

    def post(self, path: str, json: dict | None = None, params: dict | None = None, timeout: float = 30.0):
        self.calls.append(("POST", path, json or params))
        return self._respond(path, "POST", params, json)

    def put(self, path: str, json: dict | None = None, timeout: float = 30.0):
        self.calls.append(("PUT", path, json))
        return self._respond(path, "PUT", None, json)

    def delete(self, path: str, timeout: float = 30.0):
        self.calls.append(("DELETE", path, None))
        return self._respond(path, "DELETE", None, None)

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
    yield fb
    assert not fb.violations, "contract violations:\n" + "\n".join(fb.violations)


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(
        f"backend contract: {STATS['requests']} requests and {STATS['responses']} responses "
        f"checked against the OpenAPI snapshot (backend commit {CONTRACT.backend_commit[:7]})")
