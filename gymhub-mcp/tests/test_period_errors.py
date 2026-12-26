"""An invalid period reaches the model as the tool's own error, not as a failed output validation."""

import asyncio

import server


def test_get_workouts_in_period_returns_its_error_envelope():
    args = {"start_date": "nope", "end_date": "2026-06-30"}
    result = asyncio.run(server.mcp.call_tool("get_workouts_in_period", args))
    assert "YYYY-MM-DD" in str(result)
