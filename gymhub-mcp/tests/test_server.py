"""server.py: the 36 MCP wrappers must hand the right dict keys to read_tools / write_tools.

The wrappers are thin, so nothing else exercises them: a renamed parameter silently reaches
the tool as a missing key and the tool falls back to its default. These tests read the keys
each tool module really uses (from its source) and compare them with what the wrapper sends,
then run every wrapper end to end against the contract-checked fake backend.
"""

import ast
import asyncio
import inspect
import pathlib

import pytest

import card_tools
import read_tools
import server
import write_tools

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Tools that change data and must be confirmed by the user (``get_memories`` only reads).
WRITE_TOOLS = {
    "create_workout", "add_set_to_workout", "sync_pending_cardio", "sync_health_to_workout",
    "save_memory", "log_weight", "delete_weight_log", "request_exercise",
}
MODULES = {"read_tools": read_tools, "write_tools": write_tools, "card_tools": card_tools}
# Modules whose tools ``read_tools`` re-exports.
TOOL_MODULES = ("catalog_read_tools", "insight_tools")


def _tools():
    return {t.name: t for t in asyncio.run(server.mcp.list_tools())}


def _wrapper_targets() -> dict[str, tuple[str, str]]:
    """tool name -> (module, function) that serves it, read from the ``@_tool(module)`` declarations."""
    targets = {}
    for node in ast.parse((ROOT / "server.py").read_text()).body:
        if not isinstance(node, ast.FunctionDef) or node.name == "_tool":
            continue
        (decorator,) = node.decorator_list
        assert isinstance(decorator, ast.Call) and decorator.func.id == "_tool", f"{node.name} is not a tool declaration"
        assert len(node.body) == 1 and isinstance(node.body[0], ast.Expr), f"{node.name}: a declaration has no code"
        targets[node.name] = (decorator.args[0].id, node.name)
    return targets


def _keys_read(module: str, function: str) -> tuple[set, set]:
    """(all keys, keys that are required) the tool function reads from ``args``."""
    # The tool may live in a module that ``read_tools`` only re-exports.
    fn = next(
        n
        for name in (module, *TOOL_MODULES)
        for n in ast.parse((ROOT / f"{name}.py").read_text()).body
        if isinstance(n, ast.FunctionDef) and n.name == function
    )
    every, required = set(), set()
    for node in ast.walk(fn):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "args"
                and node.args and isinstance(node.args[0], ast.Constant)):
            every.add(node.args[0].value)
        elif (isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == "args"
                and isinstance(node.slice, ast.Constant)):
            every.add(node.slice.value)
            required.add(node.slice.value)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "bounded_days":
            every.add("days")
    return every, required


TARGETS = _wrapper_targets()

# Parameters a wrapper offers to the model that the tool never reads. They would be excluded
# from the generic key check; there are none right now and a new one needs a reason here.
DEAD_PARAMS: dict[str, set] = {}


def test_there_are_43_tools_35_read_and_8_write():
    tools = _tools()
    assert len(tools) == 43
    assert set(tools) == set(TARGETS)
    assert WRITE_TOOLS <= set(tools)
    assert len(set(tools) - WRITE_TOOLS) == 35


def test_every_wrapper_forwards_to_the_function_of_the_same_name():
    assert {name: fn for name, (_mod, fn) in TARGETS.items() if name != fn} == {}


def test_every_tool_function_is_exposed_by_a_wrapper():
    exposed = set(TARGETS.values())
    public = {(m, n) for m, mod in MODULES.items() for n, f in inspect.getmembers(mod, inspect.isfunction)
              if not n.startswith("_") and f.__module__ == m and "args" in inspect.signature(f).parameters}
    assert public - exposed == set()


@pytest.mark.parametrize("name", sorted(TARGETS))
def test_wrapper_sends_the_keys_the_tool_reads(name, monkeypatch):
    module, function = TARGETS[name]
    monkeypatch.setattr(server, "TOKEN", "tok-42")
    seen = {}

    def recorder(args, *rest):
        seen.update(args=args, rest=rest)
        return {"ok": True}

    monkeypatch.setattr(MODULES[module], function, recorder)
    wrapper = server.mcp._tool_manager.get_tool(name).fn
    sig = inspect.signature(wrapper)
    required = {p: _dummy(p) for p, v in sig.parameters.items() if v.default is inspect.Parameter.empty}
    assert wrapper(**required) == {"ok": True}

    every, must_have = _keys_read(module, function)
    assert set(seen["args"]) == set(sig.parameters), "every parameter reaches the tool, and nothing else"
    assert set(seen["args"]) - DEAD_PARAMS.get(name, set()) <= every, f"{name} sends keys {set(seen['args']) - every} that {function} never reads"
    assert must_have <= set(seen["args"])
    assert seen["rest"] == (("tok-42",) if module == "write_tools" else ())


def test_generate_workout_plan_reads_duration_weeks():
    assert "duration_weeks" in _keys_read("read_tools", "generate_workout_plan")[0]


def test_suggest_recovery_protocol_reads_reason():
    assert "reason" in _keys_read("read_tools", "suggest_recovery_protocol")[0]


def _dummy(param: str):
    return {"exercises": [], "value": "80", "weight_kg": 80.0, "duration_weeks": 4,
            "focus_muscle_groups": ["pecho"]}.get(param, "2026-06-01" if "date" in param or "time" in param else "x")


def test_a_wrapper_with_a_none_optional_does_not_break_the_tool(fake):
    fake.set("/analytics/max-lifts", [])
    assert server.get_exercise_prs(exercise_name=None) == {"prs": []}
    fake.set("/analytics/frequency", [])
    assert "error" not in server.get_exercise_frequency(muscle_name=None)


def test_the_token_is_read_from_the_environment(monkeypatch):
    import importlib

    monkeypatch.setenv("GYMHUB_TOKEN", "t-env")
    monkeypatch.setattr("dotenv.load_dotenv", lambda *a, **k: None)
    reloaded = importlib.reload(server)
    try:
        assert reloaded.TOKEN == "t-env"
    finally:
        monkeypatch.undo()
        importlib.reload(server)


def test_every_tool_schema_is_a_flat_object_the_ai_server_can_convert():
    for name, tool in _tools().items():
        assert tool.inputSchema["type"] == "object", name
        assert tool.description, f"{name} needs a docstring: the model reads it"


# --------------------------------------------------------------------------
# Every wrapper end to end: wrapper -> tool -> client -> contract-checked backend
# --------------------------------------------------------------------------

SMOKE_ARGS = {
    "get_exercise_history": {"exercise_name": "Press Banca"},
    "get_exercise_detail": {"exercise_name": "Press Banca"},
    "search_exercises": {"query": "press"},
    "get_weight_progress": {"exercise_name": "Press Banca"},
    "show_chart": {"chart_id": "workout_frequency"},
    "propose_weekly_plan": {"title": "Week", "start_date": "2030-01-07", "days": [{"weekday": 0}]},
    "show_pr": {"exercise_name": "Press Banca"},
    "show_workout_summary": {"workout_id": "w-1"},
    "suggest_replies": {"items": [{"label": "Yes", "message": "Yes"}]},
    "get_workout_count_in_period": {"start_date": "2026-06-01", "end_date": "2026-06-30"},
    "get_workouts_in_period": {"start_date": "2026-06-01", "end_date": "2026-06-30"},
    "get_workout_detail": {"workout_id": "w-1"},
    "get_exercise_media": {"exercise_name": "Press Banca"},
    "create_workout": {"title": "Pecho", "start_time": "2026-06-01T18:00:00", "end_time": "2026-06-01T19:00:00"},
    "add_set_to_workout": {"workout_id": "w-1", "exercise_name": "Press Banca", "value": "80", "measurement": "kg"},
    "sync_health_to_workout": {"workout_id": "w-1"},
    "save_memory": {"key": "goal", "value": "hypertrophy"},
    "log_weight": {"date": "2026-06-01", "weight_kg": 80.0},
    "delete_weight_log": {"date": "2026-06-01"},
    "request_exercise": {"exercise_name": "Remo", "muscle_name": "espalda"},
    "analyze_performance_correlation": {"metric1": "weight", "metric2": "sleep_duration"},
    "predict_performance_trend": {"exercise_name": "Press Banca"},
    "generate_workout_plan": {"duration_weeks": 4, "focus_muscle_groups": ["pecho"], "goal": "fuerza"},
}


@pytest.mark.parametrize("name", sorted(TARGETS))
def test_every_wrapper_runs_against_the_contract_checked_backend(name, fake, monkeypatch):
    class AiResponse:  # save_memory / get_memories talk to the ai-server, not to the backend
        def raise_for_status(self):
            pass

        def json(self):
            return []

    monkeypatch.setattr(server.write_tools.httpx, "post", lambda *a, **k: AiResponse())
    monkeypatch.setattr(server.write_tools.httpx, "get", lambda *a, **k: AiResponse())
    wrapper = server.mcp._tool_manager.get_tool(name).fn
    result = wrapper(**SMOKE_ARGS.get(name, {}))
    assert isinstance(result, (dict, list)), name  # get_workouts_in_period returns a list
    assert fake.violations == []
