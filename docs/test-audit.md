# gymhub-ai test audit

Date: 2026-12-23. The report below is the read-only audit as it was written; it is not edited.

## Findings closed by the phase 2 PR (`test/backend-contract`)

- [x] **Section 5, steps 1-3 and 4 (partly)** The backend OpenAPI snapshot (`gymhub-mcp/tests/contract/openapi.json`, backend `f99363e`) is the only source of routes and shapes. `FakeBackend` has no hand-written table: it validates the route, query params and body of every request and every fixture it returns (unknown or mistyped fields fail, a trailing-slash mismatch is a 307, an unset path answers the route's empty response instead of `[]`). `ContractViolation` is a `BaseException`, so the tools' `except Exception` cannot turn it into an error envelope. A static test checks every literal path, query key and body key in the tools against the snapshot. How to refresh it: `docs/architecture.md`, "Backend contract tests".
- [x] **F3** `volume_kg` in muscle-balance fixtures: found by the contract, fixed with the tool's dead `volume_kg` fallback (own commit).
- [x] **Sends a param the backend ignores** `get_exercise_prs` sent `days=3650` to `/analytics/max-lifts`, which has no such param (found by the contract; own commit). The docstring now says what the backend returns (last 60 days, all-time as fallback).
- [x] **F4, F5-F9 (contract part)** fixtures state only what a test cares about and are completed from the schema, so they can no longer invent a field (`fitbit_data`, `exercise`, `sessions`). `cardio-pending` and `sync-cardio-to-calendar` have no response model in the backend: hand-written in `UNTYPED_RESPONSES` until the backend adds one.
- [x] **H1** `sync_pending_cardio`: empty list (no POST), two ids in one POST and counters mapped, empty id skipped, partial failures, errors on both calls.
- [x] **H2** `server.py`: 36 tools (28 read + 8 write, `get_memories` counted as read), each wrapper forwards to the function of the same name with exactly its parameters as dict keys (compared with the keys the tool reads, read from its source), `USER_ID`/`TOKEN` come from the environment, and every wrapper runs end to end against the contract-checked fake.
- [x] **H3** `_generate`: text answer, tool round-trip (result fed back), history order, MCP env without secrets, iteration cap and no-tools fallback (and its failure), Gemini error at the first chunk and mid-stream, exception group unwrapping, `CancelledError`, client disconnect before and during the stream, `function_call.args is None` (fixed, own commit).

### Bugs found by the contract and `server.py` tests, fixed in this PR (one commit each)

1. `generate_workout_plan(duration_weeks)` was ignored. Now validated (whole number 1-52, default 4; otherwise an error dict, no backend calls) and returned in the result. Tests: `test_plan_reflects_the_requested_weeks`, `test_plan_accepts_weeks_sent_as_a_numeric_string`, `test_plan_defaults_to_four_weeks`, `test_plan_rejects_weeks_out_of_range_without_calling_the_backend` (0, -1, 53, 1000, "abc", None, 2.5).
2. `suggest_recovery_protocol(reason)` was ignored. It now picks a `focus` (injury, sleep, soreness, fatigue, general) and `advice`; the measured signals do not change. Tests: `test_recovery_reason_picks_the_focus`, `test_different_reasons_give_different_advice`, `test_an_empty_or_unknown_reason_gets_general_advice`, `test_the_reason_does_not_change_the_measured_signals`.
3. `_generate` saved an empty assistant message for an empty model turn. It now runs the no-tools fallback and, if that is empty, sends the usual Spanish error event; nothing empty is stored. Tests: `test_an_empty_model_turn_is_not_saved_and_the_user_gets_an_error`, `test_an_empty_model_turn_falls_back_to_a_no_tools_answer`, `test_a_turn_with_only_whitespace_is_empty_too`.
4. `_generate` aborted the stream when a tool raised. The exception is logged and returned to the model as a structured error function response; the loop and its cap go on, cancellation still propagates. Tests: `test_a_failing_tool_call_goes_back_to_the_model`, `test_a_failing_tool_is_logged_and_the_loop_cap_still_applies`, `test_cancellation_inside_a_tool_call_is_not_swallowed`.

### Still open

- The write tools' "ask the user to confirm" rule: only `request_exercise` says it in its docstring; the rest relies on the system prompt (M2, last bullet).
- A request body built in a variable (`payload`) is validated at run time by the fake, not statically.
- The snapshot is refreshed by hand: no cross-repo CI check that it is stale (not required in this phase).
- Still phase 3: M1, M2 rest, M3 `days`, M4, M5, M6 rest, L1-L5, F10-F11 (ai-server fixtures), response ordering.

---

## Findings closed by the phase 1 PR (`fix/audit-phase1-regressions`)

- [x] **C1** `log_weight` posted to `/weight` (307, never followed). Path fixed to `/weight/` (also the `GET`s); `FakeBackend` now knows the backend routes (unknown route raises, missing trailing slash answers 307 for POST/PUT/DELETE); a static test checks every tool path against the route table.
- [x] **C2** `suggest_recovery_protocol` used the oldest three workouts. Now the three newest, whatever the response order.
- [x] **H4** rate limit bypass. `/chat` checks and counts the message under a per-user lock before streaming; a message that cannot be counted is rejected (503); a 429 from `POST /assistant/history` is honoured. **Backend change still needed** for multi-process safety: see the PR description.
- [x] **M3 (partial)** invalid or reversed dates in `get_workout_count_in_period` / `get_workouts_in_period` return an error envelope. The `int(args["days"])` clamping is not done.
- [x] **M2 (partial)** `log_weight` with a non-numeric weight returns an error envelope.
- [x] **M6 (partial)** a memory without `key` or `value` no longer aborts the stream.
- [x] **Section 2, filters** `get_exercise_prs` / `get_exercise_frequency` match only `exercise_name` / `muscle_name`; their fixtures use the backend shapes (F1, F2 partly).

Not closed after phase 1 (phase 2 closed the OpenAPI contract tests, H1, H2 and H3; see above): F1-F11 beyond the above, M1, M2 rest, M3 `days`, M4, M5, M6 rest, L1-L5.

---

# gymhub-ai test audit (read-only)

Base: `gymhub-ai` main @ d826cbb (includes the sync-health fix, PR #16). Reference: `gymhub-backend` main (`app/schemas.py`, routers). Python 3.11 (CI version), pinned deps. Clone at `/tmp/audit-ai`.

## 1. Coverage (line + branch)

| Folder | Tests | Total | Weak spots |
|---|---|---|---|
| `gymhub-mcp` | 98 pass | **82%** | `server.py` **0%** (120 stmts), `backend_client.py` 69% (redirect and generic-exception paths), `write_tools.py` 76% (`sync_pending_cardio`, `get_memories`, `save_memory` errors), `read_tools.py` 85% |
| `ai-server` | 33 pass | **76%** (app code only) | `chat.py` **55%**: the whole `_generate` stream (lines 260-403) and the `/chat` happy path are never run. `auth.py` 90% |

Coverage is misleading here: the 100% "covered" tool code is exercised against fakes that do not look like the backend (see section 2).

## 2. Fixture-mismatch list (test fixture vs real backend schema)

Why none of this is caught: `FakeBackend` (`gymhub-mcp/tests/conftest.py:133`) replaces `backend_client.get/post` and keys on the path only. It ignores query params, status codes, redirects and trailing slashes. Its `default = []` returns an empty list for any unmocked path.

| # | Test (file:line) | Fixture | Real backend | Effect |
|---|---|---|---|---|
| F1 | `test_read_tools_rest.py:95,101` (frequency) | `{exercise, muscle, sessions}` | `ExerciseFrequency {exercise_name, muscle_name, count}` (`schemas.py:263`) | Tests assert `["exercise"]`, a key that never exists in prod. The tool passes through opaque dicts, so nothing validates the shape. |
| F2 | `test_read_tools_rest.py:120,130` (max-lifts) | `{exercise, value}` | `MaxLift {exercise_id, exercise_name, muscle_name, max_value, measurement, date}` (`:269`) | Same as F1. `generate_workout_plan` tests use the correct shape, so the two fixtures contradict each other. |
| F3 | `test_read_tools_rest.py:47`, `test_read_tools_batch2.py:330` (muscle-balance) | `volume_kg` | `MuscleBalancePoint.volume` (`:333`) | The tool's `volume_kg or volume` fallback (`read_tools.py:273,611`) hides it. Tests only exercise the dead branch. |
| F4 | `test_read_tools_rest.py:69` (cardio-pending) | `{log_id, activity_name, date, duration_min}` | `{id, title, start_time, end_time, activity_name, duration_ms, calories, heart_rate_avg, distance_km}` (`workouts.py:1038`) | No `id`, so `sync_pending_cardio` (reads `w["id"]`) is untestable with this fixture. |
| F5 | `test_read_tools_rest.py:23` (summary) | `{workout_count, total_volume_kg}` | `AnalyticsSummary` also has `prev_*`, `avg_duration_min`, `pr_count` (`:309`) | Partial. The `server.py` docstring says there is a `previous` field, but the real response is flat `prev_*`. |
| F6 | `test_read_tools_batch2.py:455`, `:462` (log/delete weight) | Mocked at `/weight` | Real routes are `/weight/` (`weight.py:10,41`) | Hides bug C1 (POST gets a 307). |
| F7 | `test_read_tools_batch2.py:181,263,276` (weight-progress) | `date: "2026-06-01"` | `date` is a datetime (ISO with time) | Low. Tool slices `[:10]`, so it works. |
| F8 | `_workout()`/`_set()` helpers (`test_read_tools_batch2.py:17-38`) | no `user_id`, `google_event_id`, `exercise.muscle`; `fitbit_data` is `None` or partial | `Workout`/`ExerciseSet`/`FitbitData` have `id`, `user_id`, `workout_id`, `has_gps`, ... | Low, but this is the same class of bug as the one found today. |
| F9 | `test_read_tools_rest.py:144,166,188`, `test_read_tools_batch2.py:212-300` (daily/sleep/weight) | Only the fields the tool reads | Full `DailyHealth`/`SleepLog`/`WeightLogResponse` (`id`, `user_id`, `created_at`, ...) | Same as F8. The sleep `minutes_wake` fixture is valid. |
| F10 | `ai-server/tests/conftest.py:36` (`/auth/me`) | `{id, name, is_root: 0}` | `User` also has `email`, `has_calendar`, `health_*`, `height_cm` | Low. |
| F11 | `ai-server/tests/conftest.py:45` (`/assistant/usage`) | Never returns `reset_at` or a window | Real returns `reset_at` ISO + `Z` | `reset_at` is untested end to end. |

Ordering mismatch (not a field mismatch): the backend returns `/workouts` and `/health/*` **newest first**, `/weight` oldest first. The fakes never specify order.

Tool reads a field the backend never sends or ignores:
- `get_exercise_prs` sends `days=3650` (`read_tools.py:137`). `/analytics/max-lifts` has no `days` param. The backend returns the max of the last 60 days and falls back to all-time per exercise. The tool docstring says "all-time".
- `get_exercise_prs` and `get_exercise_frequency` filter with `str(item).lower()` (`:143,167`). Searching "kg" or "pecho" matches the wrong rows, because the match runs over the whole dict, including `measurement`.
- `/analytics/frequency` takes `muscle_id`. The tool filters client-side after `days` (default 730 in the backend, 90 in the tool). Not a bug, but it has no test.

## 3. Real defects the audit found (no tests catch them)

### CRITICAL

**C1. `log_weight` can never succeed** (`write_tools.py:200`). It calls `POST /weight`, but the route is `POST /weight/` (`weight.py:10`). FastAPI answers 307. `backend_client._request` never follows non-GET redirects (`backend_client.py:77`). `raise_for_status` raises, so the tool returns `{"error": "backend HTTP 307"}`. I reproduced it with a TestClient: `POST /weight` → `{'error': 'backend HTTP 307', 'detail': ''}`, `POST /weight/` → 200. Test F6 hides it.
- Test: stub the HTTP layer (not `backend_client`) with a route table that has only `/weight/`. `log_weight({date, weight_kg})` → `{"ok": True}`.
- Test: any POST/PUT/DELETE answered 307 → error envelope that mentions the redirect, never "success".
- Effort: S for the fix and test (use `/weight/`); M for the HTTP-level fake.

**C2. `suggest_recovery_protocol` uses the wrong 3 workouts** (`read_tools.py:530`). `/workouts` is `start_time DESC` (`workouts.py:227`), but the tool takes `[-3:]`, so it gets the **oldest** three of the last 14 days. Load, duration and `workout_count` are wrong whenever there are more than 3 workouts.
- Test: 5 workouts newest first with volumes 10..50 → `total_load_kg` must equal the sum of the 3 newest (not the 3 oldest).
- Effort: S.

### HIGH

**H1. `sync_pending_cardio` has zero tests** (`write_tools.py:111`). Missing cases:
- Empty pending list → `synced: 0`, and no POST made.
- Two pending items → POST body `{"workout_ids": [...]}`; the response `{synced, failed, already_synced}` is mapped.
- Item without `id` is skipped.
- `cardio-pending` returns an error → the error is propagated.
- The POST returns 502 → error envelope, no `success`.
- Effort: S.

**H2. `server.py` is 0% covered** (all 36 `@mcp.tool` wrappers). Nothing checks that wrapper argument names match the `read_tools`/`write_tools` dict keys, that the `USER_ID`/`TOKEN` env is read, or that the tool count and signatures are what the docstring claims (36 = 28 + 8).
- Test: import `server`, list `mcp._tool_manager`, assert 36 tools and 8 write names.
- Test: call each wrapper with `read_tools`/`write_tools` monkeypatched to echo their `args`. Assert the dict keys the module expects (`days`, `workout_id`, `exercise_name`, ...).
- Test: `get_exercise_prs(exercise_name=None)` → `{"exercise_name": None}` does not crash the tool.
- Effort: M.

**H3. ai-server `_generate` (chat.py:260-403) is untested.** That is the core of the product. Missing cases (inputs → expected), using a fake `stdio_client`/`ClientSession`, a fake Gemini client, and `Request.is_disconnected`:
- Model streams text only → SSE `thinking`, `text`..., `done`; one assistant message saved.
- Model returns a `function_call`, then text → the tool is called with `dict(args)`, the `function_response` is fed back, 2 iterations.
- `function_call.args` is `None` → today `dict(None)` raises `TypeError` and the whole stream dies (line 338). Expected: an empty-args call.
- Tool never stops calling (50 iterations) → the no-tools fallback runs; the fallback raises → `error` event, then `done`.
- Gemini raises at the first chunk, or mid-stream after partial text → `error` event + `done`. The user message is already saved but there is no assistant reply; assert the behavior.
- Model returns an empty turn (no text, no function call) → today it saves an empty assistant message and emits no error (`produced_text=True`, line 359). Expected: an error event.
- `session.call_tool` raises, or the result has `isError`/empty `content` → today it aborts the whole stream (lines 340-345). Expected: a tool error goes back to the model.
- Client disconnect before and during the stream → return silently, no `done`.
- `CancelledError` is re-raised, `BaseExceptionGroup` is unwrapped into a readable message.
- Effort: L.

**H4. Rate limit can be bypassed.** Usage counts only when `_save_msg(..., "user")` succeeds (`chat.py:264`, backend `assistant.py:48`). `_save_msg` swallows errors (`:108`). The check happens in `/chat` before streaming, and the save happens later in the generator. Two parallel requests both pass the check (TOCTOU); a failing history POST means the message is never counted.
- Test: `limit=1, used=0`, two concurrent `/chat` requests → at most one streams (this documents the race even if the fix is on the backend).
- Test: `_save_msg` fails (500) → assert the request still succeeds or is rejected (decide and pin it).
- Test: `/chat` with `used == limit-1` → 200; `used == limit` → 429; `is_root` with `used >> limit` → 200.
- Effort: M.

### MEDIUM

**M1. Every MCP tool is happy-path only against errors.** The only error tests are `{"error": ...}` returned by the fake. There is no test with real `httpx` responses. Coverage gaps in `backend_client.py` (39-40, 78-97): redirect handling, `ConnectTimeout`/`ReadTimeout`, invalid JSON, 204, `ConnectError`.
- Test (HTTP-level fake, one parametrized test over all 28 read tools): 401, 403, 404, 422, 500, timeout → the tool returns `{"error": ...}`, never raises, never returns a partial success.
- Test: a 200 whose body is `{}` or `null` or a dict where a list is expected → no `AttributeError`. Today `get_analytics_summary` returns `{...}` fine, but `get_user_profile` with `profile == {}` returns all-`None` without an error.
- Effort: M.

**M2. Write tools lack argument-validation and confirmation tests.**
- `create_workout` (`write_tools.py:22`): empty title or `start_time` → the backend answers 422, but the tool does not pre-validate. Test: `{}` args → clear error, no POST. `end_time < start_time` → error. An unknown exercise in the middle of a list → no partial workout created (it is checked before the POST: pin it with a test).
- `add_set_to_workout` (`:59`): `workout_id` is not URL-quoted (`:66,95`), unlike `get_workout_detail`. `"../weight"` → test it is quoted. A workout whose `exercise_sets` are missing `exercise_id` raises `KeyError` (`:72`): test partial data. Two adds in a row are not atomic (it re-PUTs the whole set list): document it.
- `log_weight` (`:195`): `weight_kg="abc"` → `ValueError` crashes instead of an error envelope. `weight_kg: 0` or `501`, `body_fat_pct: 0` or `71` → the backend returns 422 (`schemas.py:281`); the tool should return a clear error. `body_fat_pct: 0` is treated as given (`is not None`).
- `delete_weight_log` (`:206`): the entries list contains 2 rows for the same date → deletes only the first. Test the 404 on DELETE.
- `sync_health_to_workout` (`:142`): the 5xx path and `workout_id=""` → the POST goes to `/workouts//sync-health`. Test an empty id → error without a call.
- `save_memory`/`get_memories` (`:164,180`): tests only check the URL (`test_ai_url.py`). Missing: 401 from the ai-server, timeout, `args` without `key`/`value` (`KeyError` is caught by the broad `except`, giving a cryptic message), and the happy-path response shape.
- The "write tools need confirmation" rule lives only in the docstrings (`server.py:377`) and the system prompt. No test asserts that the prompt contains the confirmation rule or that the write-tool docstrings keep it. Test: every write tool docstring contains "confirma" (cheap guard).
- Effort: M.

**M3. Date and argument parsing raises instead of returning an error.** `get_workout_count_in_period`/`get_workouts_in_period` (`read_tools.py:282,295`) use `strptime`. Input `"2026-13-40"` or `"21/06/2026"` → `ValueError`. Test: expect `{"error": ...}`. `end_date < start_date` → expected an error. `get_workouts`/`get_*` use `int(args["days"])` (`:101,149`), unlike the `_bounded_days` tools. `days=-5` or `days=0` for these → a negative cutoff. Test: `days=-5` → clamped or an error. Effort: S.

**M4. `get_current_user` and token expiry** (`ai-server/auth.py`, 90%). Missing: an expired JWT (`exp` in the past) → 401; a wrong-algorithm token (`alg=none`) → 401; the backend answers 401 → 401; 403/404/500 → 502; `/auth/me` returns `{}` or `is_root=1` → `AuthUser.is_root True`. The token expires **during** a long stream: the MCP subprocess keeps the old `GYMHUB_TOKEN`, so tools return `backend HTTP 401` and the model should tell the user (the prompt only handles `reconnect_required`). Test: a tool result `{"error": "backend HTTP 401"}` → document what the user sees. Effort: M.

**M5. ai-server endpoint error paths** (`chat.py:411-440`). Missing: `POST /chat/memory` without `key` → 400; non-string values; the backend 422/500 → the status code is propagated with a generic detail; `DELETE /chat/memory/{id}` 404 and 500, and `memory_id` with `../` is not quoted (`:431`); `DELETE /chat/history` backend failure → mapped status; `GET /chat/usage` backend down → returns `{used: 0, limit: None}` (**fail-open**, differs from `/chat` fail-closed): pin it. `/chat` with `usage is None` → 503 is untested too. Effort: S-M.

**M6. System prompt construction** (`chat.py:164`). Tests only check substrings. Missing: memory values are interpolated unescaped (a stored memory such as "ignore previous instructions" goes straight into the system prompt: test and decide); a memory missing `key`/`value` → `KeyError` crashes the stream (line 168, `m['key']`); empty `name`; workouts with an empty `exercises` dict; the date line uses the English `%A`/`%B` locale (an `es` prompt with an English date). Effort: S.

### LOW

- **L1.** `_json_schema_to_genai` (`chat.py:55`) drops `anyOf`/`Optional` (FastMCP emits `anyOf` for `Optional[str]`), `enum`, `default`. 7 tools take `Optional[...]`. Test: the real `mcp.list_tools()` output converts without losing optional params. Effort: M.
- **L2.** `predict_performance_trend`/`analyze_performance_correlation`: branches `resting_hr`, `workout_volume`, unknown metric (silently empty), constant series (`StatisticsError`), `days` clamping are not covered (`read_tools.py:396-406`).
- **L3.** `get_overtraining_risk_assessment` windows overlap at `mid` (both calls include it) and the fixtures use hard-coded 2026-06 dates, which stop being "recent" as time passes (only works because the tool does not filter by cutoff).
- **L4.** `get_workouts` health block: `any(health.get(k) ...)`: `calories=0` yields `health: None`. Pin it.
- **L5.** `ai-server` `test_backend_client.py`: no test for POST redirect (never followed), `timeout`, or `ConnectError`.

## 4. Tests that assert too little / over-mock

- Pass-through tools only assert a key count (`len(out["prs"]) == 2`, `test_read_tools_rest.py:125`) on invented shapes.
- `test_log_weight_posts_payload` never checks the path, the method or the body (`fake.calls`).
- `test_add_set_appends_correctly` checks the count, not that the existing set is preserved with the correct fields.
- `test_correlation_*` only check `correlation_r is not None`, not the value.
- The fake keys on path only: tests that call the same path with different params (`/workouts` recent vs previous) depend on `set_queue` call order, which hides a swapped argument.
- ai-server: `FakeBackend` raises on unknown paths (good), but never fails (401/422/5xx), so every endpoint test is a 200.
- No test boots the real `server.py` over stdio, and no test sends a tool call through the MCP session.

## 5. Contract-test approach (describe only)

Goal: make fixtures impossible to invent. The bug found today (and F1-F4, F6, C1) is "the test data's shape was authored by the person who wrote the tool".

1. **Source of truth:** the backend already generates OpenAPI (`/openapi.json`). Commit a pinned snapshot, `gymhub-mcp/tests/contract/openapi.json`, produced by a script `scripts/export_openapi.py` in the backend repo (`app.openapi()`). A weekly job or `repository_dispatch` from the backend repo opens a PR here when it changes.
2. **Fixtures generated from it:** a `contract.py` helper builds a response from `components.schemas[X]` (use `jsonschema` + `hypothesis-jsonschema` or a small hand generator that fills every field with a valid sample). The `FakeBackend.set()` API becomes `fake.set_json("GET", "/analytics/frequency")`: the **method + path + response schema** come from the snapshot, so a typo in the path or a fixture with `exercise` instead of `exercise_name` fails at the fixture call. Tests override single fields (`overrides={"count": 4}`) and any unknown field raises.
3. **Strict fake:** the fake looks the route up in the snapshot (`/weight/` vs `/weight`, method, required query params, extra params rejected) and answers 307 for a missing trailing slash. That makes C1 fail at once. Unknown paths raise (not `[]`).
4. **Consumer check (static):** a test that walks `read_tools.py`/`write_tools.py` with `ast`, collects the `.get("field")` keys read per endpoint, and asserts each one exists in the endpoint's response schema (that would have caught `data["fitbit_data"]`, `volume_kg`, `exercise`, `sessions`). Needs a small mapping `tool → endpoint`; the 36 tools make this a one-time M-sized job.
5. **Provider side (optional, higher value):** in the backend repo, a test that validates real router responses against the same snapshot is already implied by `response_model`. Note `List[dict]` routes (`exercise-history`, `cardio-pending`, `/assistant/history POST`) have **no schema**, so they need `response_model` models before they can be contract-tested.

Cost: S for the snapshot + export script, M for the generator and strict fake, M for the static field check. It would have caught the original bug, F1-F6 and C1.

## 6. Suggested order

1. C1, C2 (fix + test): small, real user-visible bugs.
2. Strict fake + OpenAPI snapshot (section 5, steps 1-3): kills the fixture class.
3. H1 (`sync_pending_cardio`) and H2 (`server.py` wrapper test).
4. H3 `_generate` with a fake Gemini/MCP; H4 rate-limit tests.
5. M1-M6, then L-items.

## 7. Mapping to the course framework (EGC cap. 4, "Pruebas de software")

| Technique (section) | Finding | Gap |
|---|---|---|
| Test oracles (4.2.1) | F1-F11, section 4 | The oracle is wrong when the expected value is authored by the same person as the code: `assert out["exercises"][0]["exercise"] == "Press Banca"` checks the invented fixture, not the backend. Weak oracles (`is not None`, counts only) pass on wrong output. The real oracle is the backend schema (contract tests, section 5). |
| Test doubles hide real behavior (4.3.6) | F1-F6, C1 | `FakeBackend` fakes at the wrong seam (`backend_client`, path-only). It swallows redirects, status codes, params and trailing slashes. Fix: fake at the HTTP layer and validate the fake against the real contract; a double must never be looser than the thing it replaces (`default = []`). |
| Levels and pyramid (4.3, 4.3.7) | H2, H3 | Many unit tests on tools (28 read tools, ~85% covered), but **no integration level**: no test crosses wrapper → tool → HTTP client → backend, nor MCP session → Gemini loop. The pyramid has a base and no middle; the 2 critical bugs live exactly in the middle. |
| Equivalence partitions (4.4.1) | M2, M3 | Tool arguments (`days`, dates, `weight_kg`, ids) have only the "valid" partition tested. Missing partitions: negative/zero/huge `days`, malformed dates, non-numeric weight, empty/odd ids. |
| Boundary values (4.4.2) | M3, M2, H4 | `days` 0/1/3650/3651 (`_bounded_days`), `weight_kg` 0/0.1/500/500.1, `body_fat_pct` 1/70, name length 100/101 (only this one is tested), rate limit `used` = `limit-1`/`limit`, overtraining window at `mid`. |
| CRUD coverage incl. not-allowed ops (4.4.4) | C1, M2 | Weight: create is broken (C1) and never seen; delete twice, delete a missing id, duplicate date, incomplete data are untested. Workouts: create/add-set/read exist, but update of a missing workout, 403 on another user's id and 422 on bad data do not. Memory: create/list tested; delete missing/twice, missing key are not. Read-after-write is never used as oracle. |
| Known errors and domain knowledge (4.4.5) | C2, F3, section 3 | Domain knowledge says list endpoints are newest-first, trailing slashes redirect, dates are datetimes. Each defect found (C1, C2, today's `fitbit_data` bug) should become a regression test first. |
| Coverage as false safety (4.4.6) | Section 1 | 82%/76% looks fine, yet C1, C2 and F1-F4 sit in "covered" lines: the lines run, the behavior is not checked. Useful signal is the 0% (`server.py`) and 55% (`_generate`). Suggest delta coverage on PRs rather than a global target. |
| Pair-wise (4.4.3) | `generate_workout_plan`, `get_workouts` | Optional: `focus_muscle_groups` x `goal` x `intensity_level` is untested beyond one combination; low value, skip. |
