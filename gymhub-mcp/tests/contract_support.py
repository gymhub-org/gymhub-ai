"""Backend contract: the OpenAPI snapshot is the only source of routes and shapes.

``FakeBackend`` (``conftest.py``) never answers from a hand-written table. It looks every
call up here, so a tool that calls a path the backend does not have, sends a field the
backend does not accept, or a test fixture that invents a field, fails loudly.

The snapshot (``contract/openapi.json``) is generated from gymhub-backend ``main`` with
``scripts/export_openapi.py``; see ``docs/test-audit.md`` for how to refresh it.

Strictness (a test double must not be more permissive than what it replaces):

- Objects reject keys the schema does not declare. Pydantic does not emit
  ``additionalProperties: false`` itself, but the backend never sends or reads undeclared
  fields in a typed response, so an unknown key in a fixture is always an invention.
- Types, enums, ranges and ``date``/``date-time`` formats are enforced.
- Query parameters must be declared by the route (and the required ones sent).
- A trailing-slash mismatch is a different route (FastAPI answers 307).

Fixtures state only the fields a test cares about: ``complete`` fills the missing required
fields with schema-valid samples, recursively. Wrong or unknown fields are never filled in.
"""

import copy
import datetime
import json
import pathlib
import re
from urllib.parse import urlparse

from jsonschema import Draft202012Validator, FormatChecker

SNAPSHOT = pathlib.Path(__file__).resolve().parent / "contract" / "openapi.json"
METHODS = ("get", "post", "put", "delete", "patch")


class ContractViolation(BaseException):
    """A call or fixture that does not match the backend contract.

    It derives from ``BaseException`` on purpose: the tools wrap their backend calls in
    ``except Exception`` and would otherwise turn a contract failure into an error
    envelope that a test could accept as a valid "backend error".
    """


# Responses of routes the backend declares without a schema (``List[dict]`` / ``dict``).
# Hand-written from the router code, and only until the backend declares a response model:
# ``test_contract.py`` fails once the snapshot types one of these, so the entry is removed.
UNTYPED_RESPONSES = {
    ("GET", "/workouts/cardio-pending"): {  # gymhub-backend app/routers/workouts.py list_cardio_pending
        "type": "array",
        "items": {
            "type": "object",
            "properties": {
                "id": {"type": "string"},
                "title": {"type": "string"},
                "start_time": {"type": "string", "format": "date-time"},
                "end_time": {"type": "string", "format": "date-time"},
                "activity_name": {"type": "string"},
                "duration_ms": {"type": ["integer", "null"]},
                "calories": {"type": ["integer", "null"]},
                "heart_rate_avg": {"type": ["integer", "null"]},
                "distance_km": {"type": ["number", "null"]},
            },
            "required": ["id", "title", "start_time", "end_time", "activity_name", "duration_ms",
                         "calories", "heart_rate_avg", "distance_km"],
        },
    },
    ("POST", "/workouts/sync-cardio-to-calendar"): {  # same file, sync_cardio_to_calendar
        "type": "object",
        "properties": {"synced": {"type": "integer"}, "failed": {"type": "integer"},
                       "already_synced": {"type": "integer"}},
        "required": ["synced", "failed", "already_synced"],
    },
}

_ENVELOPE_KEYS = {"error", "detail", "code", "message", "reconnect_required"}


def is_error_envelope(value) -> bool:
    """The ``{"error": ...}`` dict ``backend_client`` returns on any HTTP or transport failure."""
    return isinstance(value, dict) and "error" in value and set(value) <= _ENVELOPE_KEYS


def _format_checker() -> FormatChecker:
    checker = FormatChecker()

    @checker.checks("date-time", raises=ValueError)
    def _date_time(value):  # noqa: ANN001
        return not isinstance(value, str) or bool(datetime.datetime.fromisoformat(value))

    @checker.checks("date", raises=ValueError)
    def _date(value):  # noqa: ANN001
        return not isinstance(value, str) or bool(datetime.date.fromisoformat(value))

    return checker


FORMATS = _format_checker()


def _strictify(node):
    """Return a copy of the schema where typed objects reject undeclared keys."""
    if isinstance(node, list):
        return [_strictify(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key == "properties":
            out[key] = {name: _strictify(sub) for name, sub in value.items()}
        elif key in ("items", "additionalProperties", "anyOf", "allOf", "oneOf", "prefixItems"):
            out[key] = _strictify(value)
        else:
            out[key] = value
    if "properties" in out and "additionalProperties" not in out:
        out["additionalProperties"] = False
    return out


class Operation:
    def __init__(self, method: str, template: str, spec: dict, raw: dict):
        self.method = method.upper()
        self.template = template
        self.raw = raw
        self._spec = spec
        pattern = re.sub(r"\\\{[^}]+\\\}", "[^/]+", re.escape(template))
        self.regex = re.compile(pattern)
        self.parameters = {p["name"]: p for p in raw.get("parameters", []) if p["in"] == "query"}

    def __repr__(self):
        return f"{self.method} {self.template}"

    def _validator(self, schema: dict) -> Draft202012Validator:
        return Draft202012Validator({**schema, "components": self._spec["strict_components"]},
                                    format_checker=FORMATS)

    def request_schema(self) -> dict | None:
        body = self.raw.get("requestBody")
        return body["content"]["application/json"]["schema"] if body else None

    def response_schema(self) -> dict | None:
        """Schema of the success response; ``None`` when the backend does not declare one."""
        override = UNTYPED_RESPONSES.get((self.method, self.template))
        if override:
            return override
        for status in sorted(self.raw["responses"]):
            if status.startswith("2"):
                content = self.raw["responses"][status].get("content", {})
                return content.get("application/json", {}).get("schema")
        return None

    def check(self, schema: dict, value, what: str) -> None:
        errors = sorted(self._validator(schema).iter_errors(value), key=lambda e: list(e.path))
        if errors:
            lines = [f"  {'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errors[:6]]
            raise ContractViolation(f"{what} of {self!r} breaks the backend contract:\n" + "\n".join(lines))

    def check_request(self, params: dict | None, body) -> None:
        """Validate the query params and the JSON body a tool sends."""
        STATS["requests"] += 1
        params = params or {}
        for name in params:
            if name not in self.parameters:
                raise ContractViolation(
                    f"{self!r} does not declare the query param {name!r} "
                    f"(declared: {sorted(self.parameters) or 'none'})")
        for name, declared in self.parameters.items():
            if declared.get("required") and name not in params:
                raise ContractViolation(f"{self!r} needs the query param {name!r}")
            if name in params and params[name] is not None:
                self.check(declared["schema"], params[name], f"query param {name!r}")
        schema = self.request_schema()
        if schema is None:
            if body is not None:
                raise ContractViolation(f"{self!r} takes no body, but the tool sent {body!r}")
            return
        if body is None:
            if self.raw["requestBody"].get("required"):
                raise ContractViolation(f"{self!r} needs a JSON body")
            return
        self.check(schema, body, "request body")

    def check_response(self, value) -> None:
        STATS["responses"] += 1
        if is_error_envelope(value):
            return  # what backend_client returns for any failed call
        schema = self.response_schema()
        if schema is None:
            if value not in ({}, None):
                raise ContractViolation(f"{self!r} declares no response body, the fixture returns {value!r}")
            return
        self.check(schema, value, "response")

    def default_response(self):
        schema = self.response_schema()
        return None if schema is None else self.sample(schema)

    # Sample generation -------------------------------------------------------------

    def deref(self, schema: dict) -> dict:
        while "$ref" in schema:
            schema = self._spec["components"]["schemas"][schema["$ref"].rsplit("/", 1)[1]]
        return schema

    @staticmethod
    def _lowest(s: dict):
        if "minimum" in s:
            return s["minimum"]
        return s["exclusiveMinimum"] + 1 if "exclusiveMinimum" in s else 0

    def sample(self, schema: dict):
        """Smallest valid value of the schema (empty arrays, null where allowed)."""
        s = self.deref(schema)
        if "anyOf" in s:
            branches = s["anyOf"]
            nullable = any(b.get("type") == "null" for b in branches)
            return None if nullable else self.sample(branches[0])
        if "enum" in s:
            return s["enum"][0]
        if "const" in s:
            return s["const"]
        kind = s.get("type")
        if isinstance(kind, list):
            kind = next((k for k in kind if k != "null"), "null")
            if "null" in s["type"]:
                return None
        if kind == "string":
            fmt = s.get("format")
            if fmt == "date-time":
                return "2026-01-01T00:00:00"
            if fmt == "date":
                return "2026-01-01"
            if fmt == "email":
                return "user@example.com"
            return "x" * s.get("minLength", 0)
        if kind == "integer":
            return int(self._lowest(s))
        if kind == "number":
            return self._lowest(s)
        if kind == "boolean":
            return False
        if kind == "array":
            return []
        if kind == "object" or "properties" in s:
            return {name: self.sample(s["properties"][name]) for name in s.get("required", [])}
        return None

    def complete(self, schema: dict, value):
        """Copy of ``value`` with the missing required fields filled with samples."""
        s = self.deref(schema)
        if "anyOf" in s:
            if value is None:
                return None
            wanted = dict if isinstance(value, dict) else list if isinstance(value, list) else None
            for branch in s["anyOf"]:
                b = self.deref(branch)
                shape = {"object": dict, "array": list}.get(b.get("type"))
                if b.get("type") != "null" and (wanted is None or shape is wanted):
                    return self.complete(branch, value)
            return copy.deepcopy(value)
        if isinstance(value, dict) and ("properties" in s or isinstance(s.get("additionalProperties"), dict)):
            out = {}
            props = s.get("properties", {})
            for key, item in value.items():
                if key in props:
                    out[key] = self.complete(props[key], item)
                elif isinstance(s.get("additionalProperties"), dict):
                    out[key] = self.complete(s["additionalProperties"], item)
                else:
                    out[key] = copy.deepcopy(item)  # undeclared: left as is, validation rejects it
            for name in s.get("required", []):
                if name not in out:
                    out[name] = self.sample(props[name])
            return out
        if isinstance(value, list) and "items" in s:
            return [self.complete(s["items"], item) for item in value]
        return copy.deepcopy(value)


class Contract:
    def __init__(self, path: pathlib.Path = SNAPSHOT):
        self.spec = json.loads(path.read_text(encoding="utf-8"))
        schemas = self.spec["components"]["schemas"]
        self.spec["components"]["schemas"] = schemas
        self.spec["strict_components"] = {"schemas": {n: _strictify(s) for n, s in schemas.items()}}
        self.operations = [
            Operation(method, template, self.spec, raw)
            for template, item in self.spec["paths"].items()
            for method, raw in item.items() if method in METHODS
        ]

    @property
    def backend_commit(self) -> str:
        return self.spec["info"].get("x-gymhub-backend-commit", "unknown")

    def find(self, method: str, path: str) -> Operation | None:
        """The operation answering ``method path`` exactly (no slash tolerance), or ``None``."""
        path = urlparse(path).path
        matches = [op for op in self.operations if op.method == method and op.regex.fullmatch(path)]
        # A literal segment beats a parameter: /workouts/cardio-pending is not /workouts/{id}.
        matches.sort(key=lambda op: op.template.count("{"))
        return matches[0] if matches else None


CONTRACT = Contract()

# How much the fake checked in this test run (printed by conftest's terminal summary).
STATS = {"requests": 0, "responses": 0}
