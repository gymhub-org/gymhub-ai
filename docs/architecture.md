# Architecture — gymhub-ai

```
ai-server/    Standalone FastAPI AI service (Gemini + MCP, port 8000)
gymhub-mcp/   MCP server — GymHub tools exposed to the AI
```

`ai-server/chat.py` spawns `../gymhub-mcp/server.py`, and both import `shared/`, so the folders must keep their relative layout
(`ai-server/Dockerfile` builds from the repo root). Sibling repositories: `gymhub-backend`,
`gymhub-frontend`. Project-wide docs: <https://github.com/gymhub-org/.github>.

## Shared (`shared/`)

- **`backend_transport.py`** — sends a request to the backend for both processes, following only a same-origin GET redirect so the user's token never leaves the backend's host. Authentication and error handling stay in each `backend_client.py`.

- **`workout_state.py`** — `was_done(workout)`, used by the recent workouts of the prompt, the summary card and the MCP tools that read workouts (lists and detail mark each one `done` or `planned`, the count separates them and the analyses use done sessions only): a completed set, a set from before sets had reps, duration or distance (never ticked, but real history), or health data. A session that was only planned is none of these.

## AI Server (`ai-server/`)

Standalone FastAPI service on port 8000. **Never touches the database directly** — chat history, memory, rate-limit usage, the user profile and workout data are all read and written through the backend REST API (`/assistant/*`, `/auth/me`, `/users/me/consents`, `/workouts`), authenticated with the end user's JWT. It validates the same JWT tokens as the backend (shared `SECRET_KEY`).

- **`main.py`** — Bootstrap: loads `.env`, configures CORS for the frontend origin, exposes `/health`. No database engine or table creation.
- **`backend_client.py`** — Thin `httpx` wrapper (`get`/`post`/`delete`) that calls the backend with a per-request user token. Follows only same-origin GET redirects so the token is never forwarded off-host.
- **`auth.py`** — Decodes the JWT locally (fast reject), then resolves the user via the backend `GET /auth/me`. Returns an `AuthUser` dataclass with `id`, `name`, `token`, `is_root`. No DB lookup.
- **`settings.py`** (in both `ai-server/` and `gymhub-mcp/`) — every environment variable the process reads, as functions that read when called (so tests and `.env` loading both work). The only other reads are `auth.SECRET_KEY` (fails fast at import) and the allow-list that `mcp_bridge.build_mcp_env` passes to the MCP subprocess.
- **`chat_prompt.py`** — `system_prompt(name, memories, recent_workouts, locale)` and `SUPPORTED_LOCALES`. With cards on, a weekly plan is proposed in the same turn (no plan written as text or confirmation asked first) and the card's button is never quoted by its label.
- **`chat_context.py`** — what a chat turn reads from the backend (history, memories, usage, profile locale, the recent workouts already done, with each set built from its typed fields) behind one `_read` helper that logs and falls back; `get_usage` returns `None` so the rate limit fails closed.
- **`mcp_bridge.py`** — MCP tool schemas to Gemini declarations (`mcp_to_genai_tools`), tool results as one text for the model, list results included (`tool_result_text`), and the minimal subprocess environment (`build_mcp_env`).
- **`tool_logging.py`** — what the log says about a tool call: INFO has the tool name, duration and outcome; the arguments (masked) and the error text are only at DEBUG.
- **`plan_guard.py`** — a rejected `propose_weekly_plan`: INFO logs its reason codes only; after `MAX_PLAN_REJECTIONS` (3) in one request the tool is no longer offered and the model explains the problem in words; if it names it again, a final turn runs without tools.
- **`health_consent.py`** — what may reach Gemini without the `ai_health_data` consent: an allow-list of training and catalog tools (a new tool stays hidden until added), the health fields and the free-text session `notes` removed from their results (a card keeps its own `notes`), and a history reduced to the user's own messages. No tool or prompt forwards session notes today. `is_withheld` also refuses the `sleep` chart of `show_chart`.
- **`cards.py`** — the card schemas (`chart`, `weekly_plan`, `pr`, `workout_summary`, `quick_replies`): strict, plain text only, size-capped; `validate(card)` raises `CardError`.
- **`card_texts.py`** — texts the server puts on a card in es, en and tr: default chart title and alt, and the short line stored as the message text when the model writes none. The language is the profile's, else `Accept-Language`, else Spanish.
- **`card_events.py`** — `CardCollector` turns a tool result `{summary, card}` into a `card` SSE event (the model only gets `{summary, card_shown, card_kind}`), drops invalid or surplus cards (max 4 per turn) and gives each tool a `status` code. The cards are saved with the assistant message. Everything is off unless `CHAT_CARDS_ENABLED` is true: no card tool is listed to the model and no `card`/`status` event is sent.
- **`chat.py`** — routes, the streaming generator and the rate-limit lock; it imports the three modules above (under their old private names, which the tests use). Endpoints (all persistence delegated to the backend):
  - `POST /chat` — first reads `GET /users/me/consents`: without `ai_chat` it answers 403 `{"detail": {"code": "consent_required", "purpose": "ai_chat"}}` before anything is counted or sent. Without `ai_health_data` the chat works with no health tool listed or executable, no memories, no health fields in tool results and no earlier assistant answers. Consents that cannot be read count as not granted. Then, under a per-user lock, checks the rate limit via `GET /assistant/usage` and counts the message with `POST /assistant/history` (503 if it cannot be counted, 429 if the backend refuses it), then returns a `text/event-stream` SSE response. SSE event types: `thinking`, `text`, `memory_pending`, `error`, `done`.
  - Saving a memory needs the user: `save_memory` stores nothing and the stream sends `{"type": "memory_pending", "memory": {"key", "value"}}`. The app accepts with `POST /chat/memory` and that same `{key, value}`; rejecting is just dismissing it, there is nothing to call. A proposal is not kept across reloads.
  - `GET`/`DELETE /chat/history` — proxy to `/assistant/history`.
  - `GET`/`POST /chat/memory`, `DELETE /chat/memory/{id}` — proxy to `/assistant/memory`.
  - `GET /chat/usage` — proxies `/assistant/usage` (`{used, limit, reset_at, is_root}`).

  The streaming generator spawns a MCP subprocess per request via `stdio_client`, converts MCP tool schemas to Gemini `FunctionDeclaration` objects, and runs a tool-call loop (max 50 iterations; a complex question can chain many tool calls, one per metric). If the cap is ever reached, a no-tools fallback turn guarantees a final answer. The **system prompt** enforces a strict fitness-coach personality: direct, data-driven, demanding but fair; off-topic questions get an in-character refusal. Each chat reads the user's `locale` from `GET /auth/me` (`_load_locale`) and the prompt tells the model to answer in that language (`es` or `en`) unless the user writes in another one; with no profile locale the request's `Accept-Language` decides, Spanish by default. The prompt itself is written in English (only the canned out-of-scope reply is per language). **`messages.py`** holds every user-facing text in `es`/`en` keyed by a `code`; HTTP errors are `ApiError`s (answered as `{detail, code, params?}`) and the stream's `error` events carry `message` + `code` in the same language; raw exceptions stay in the log.

Chat persistence lives in the backend (`gymhub-backend`): see `app/routers/assistant.py` in `gymhub-backend` (history, memory, and the `chat_usage`-based rate limit: 5 messages / 2 hours) backed by the `ChatMessage`, `ChatMemory` and `ChatUsage` models.

---

## MCP Server (`gymhub-mcp/`)

Model Context Protocol server launched as a subprocess by `ai-server` (one instance per chat request, stdio transport). Receives `GYMHUB_TOKEN`, `BACKEND_URL`, and `AI_URL` (falls back to the deprecated `AI_SERVER_URL`) via environment variables injected at spawn time. Like the AI server, it reaches all data through the backend REST API.

- **`server.py`** — FastMCP entry point, registers **43 tools** (35 read + 8 write). Each is a declaration (signature and Spanish docstring, which is what the model reads) under `@_tool(module)`, which forwards the arguments to the function of the same name in that module.
- **`card_tools.py`** — card tools (read-only, no write call: a test asserts it). `show_chart(chart_id, days, title, alt, exercise_name)` returns `{summary, card}` for `volume_trend`, `muscle_balance`, `workout_frequency`, `weight_progress`, `sleep` (health consent only, checked in `ai-server`) and `session_duration`, with the points shaped like the browser guard expects. The model writes only `title` and `alt` (plain text, in the user's language; left out when it gives none, the ai-server fills them from `card_texts.py` in es, en or tr); it cannot see the numbers before calling, so everything else comes from the backend. `propose_weekly_plan(title, start_date, days, notes)` returns a `weekly_plan` card: it resolves every exercise against the catalog, checks each set against its tracking type, rejects past days and writes nothing (the user adds the plan with the card's button). `show_pr(exercise_name)` shows the record from `/analytics/max-lifts`; `show_workout_summary(workout_id | last)` shows one workout (or the last one done) with its sets, records and volume, without health data; `suggest_replies(items)` offers up to 4 chips. The ai-server validates and shows the cards; these tools are only listed to the model while `CHAT_CARDS_ENABLED` is on. `propose_weekly_plan` declares the fields of its days, exercises and sets (`PLAN_DAY_SCHEMA`) and rejects with every problem at once (bounded) plus fixed `reasons` codes; an unknown set field is rejected, never dropped.
- **`read_tools.py`** — workout, analytics, health and profile read tools; all fetch the user's data through the backend REST API via `backend_client` (no direct DB access). It also re-exports the tools of `catalog_read_tools.py` (muscles, exercises, detail, search, media, requests) and `insight_tools.py` (correlation, trend, recovery, plan, overtraining), so the server and the tests import every read tool from one place.
- **`tool_helpers.py`** — helpers the read modules share: day windows (`bounded_days`, `days_cutoff_str`), set parsing and grouping.
- **`backend_client.py`** — HTTP client for the backend. Health sync errors (`detail.code` `GOOGLE_HEALTH_*`) are translated into `{error, code, message}`; `reconnect_required: true` is added when the user must reconnect Google Health. Health data comes from the provider-neutral routes `/health/{daily,sleep,sync,sync-status}` and `/workouts/{id}/sync-health`.
- **`exercise_resolution.py`** — `resolve_exercise(name)`: asks the backend (`GET /exercises/resolve`) which exercise a name means (exact, Spanish or English; no substring matching). Returns the one match, or an error dict for an ambiguous name (with its candidates), an unknown one or a backend failure; every tool that takes an exercise name returns that dict as is and writes nothing.
- **`set_fields.py`** — set-model helpers shared by the tools: build a set payload from `reps` / `weight_kg` / `duration_s` / `distance_m` (or the legacy pair), label it, and re-send stored sets losslessly. `resolve_exercise` returns the exercise's `tracking_type` (exposed by the backend since `d37e39f`); `check_for_type` rejects a set that does not fit it before anything is written (legacy pairs and unknown types are left to the backend, which validates too).
- **`write_tools.py`** — the write tools (create/update workouts, sync cardio to Calendar, log weight, save/recall memory); all call the backend REST API via `backend_client`.

| Tool | Type | Description |
|---|---|---|
| `get_workouts` | read | Recent workouts with sets and health data |
| `get_exercise_prs` | read | All-time personal records per exercise |
| `get_analytics_summary` | read | KPI comparison: current vs previous period |
| `get_exercise_frequency` | read | Most-trained exercises by session count |
| `get_exercise_detail` | read | One exercise: tracking type, muscles with role, library info, instructions (`GET /exercises/{id}`, optional `lang`) |
| `search_exercises` | read | Catalog search (`GET /exercises/search`) by name or alias and/or muscle and equipment: up to 20 hits with localized name, tracking type and matched alias, plus the total |
| `get_exercise_history` | read | Time-series of sets for one exercise: one row per set (`set_number`, `reps`, `weight_kg`, `duration_s`, `distance_m`; legacy rows `value` + `measurement`) plus the exercise's `metric` / `unit` |
| `get_weight_progress` | read | Daily max weight trend for one exercise |
| `get_daily_health` | read | Daily activity from Google Health (steps, calories, AZM) |
| `get_pending_cardio` | read | Cardio workouts not yet uploaded to Google Calendar (preview) |
| `get_sleep_logs` | read | Sleep records from Google Health with stage breakdown |
| `get_muscle_balance` | read | Weekly training volume per muscle group |
| `get_workout_count_in_period` | read | Count workouts between two dates |
| `get_workouts_in_period` | read | Detail workouts between two dates |
| `get_user_profile` | read | Name, height, latest weight |
| `get_weight_logs` | read | Weight and body fat history |
| `get_workout_frequency` | read | Workouts per ISO week, total and weekly average |
| `get_volume_trend` | read | Training volume (kg) per session over time |
| `get_session_durations` | read | Session duration in minutes with avg/min/max |
| `get_workout_detail` | read | One workout by id with sets and health data |
| `list_muscles` | read | Muscle groups, named in the user's language (optional `lang`) |
| `list_exercises` | read | Exercise catalog grouped by muscle and tracking type, with localized names (optional `lang`) |
| `get_exercise_media` | read | Tutorial videos and image of an exercise |
| `get_my_exercise_requests` | read | Status of the user's catalog requests |
| `get_goal_progress` | read | Active goals with current vs target value |
| `analyze_performance_correlation` | read | Pearson r between two health/performance metrics |
| `predict_performance_trend` | read | OLS linear trend for exercise performance |
| `suggest_recovery_protocol` | read | Recovery signals from workouts, sleep, HR |
| `generate_workout_plan` | read | Data bundle for LLM to build a custom plan |
| `get_overtraining_risk_assessment` | read | Risk level from volume, HR, sleep, mood trends |
| `create_workout` | write | Create workout with exercises and sets (one set = one row of set-model fields; legacy `value` + `measurement` still accepted) |
| `add_set_to_workout` | write | Append a set (set-model fields or legacy pair) to an existing workout; stored sets are re-sent without losing reps or distance |
| `sync_pending_cardio` | write | Upload pending cardio workouts to Google Calendar |
| `sync_health_to_workout` | write | Associate Google Health data with a specific workout |
| `save_memory` | write | Propose a memory fact; nothing is stored until the user accepts it in the app |
| `get_memories` | write | Retrieve all stored memories |
| `log_weight` | write | Log/update body weight for a date |
| `delete_weight_log` | write | Delete a weight log entry |
| `request_exercise` | write | Request a new exercise for the catalog (pending admin review) |
| `set_goal` | write | Create/update a fitness goal (upsert by type) |
| `log_nutrition` | write | Log a meal with foods and macros |
| `log_mood_and_energy` | write | Log daily mood and energy (upsert by date) |

## Backend contract tests (`gymhub-mcp/tests`)

The MCP tools only know the backend through its REST API, so the tests treat the backend's
OpenAPI schema as the oracle.

| File | Role |
|---|---|
| `tests/contract/openapi.json` | Committed snapshot of gymhub-backend's OpenAPI schema (`info.x-gymhub-backend-commit` records the commit). |
| `scripts/export_openapi.py` | Regenerates the snapshot. Read-only: imports the FastAPI app and calls `app.openapi()`. |
| `tests/contract_support.py` | Loads the snapshot: route lookup (exact path, trailing slash included), query-param / body / response validation (`jsonschema`), sample generation. |
| `tests/conftest.py` `FakeBackend` | Answers only routes of the snapshot and validates every request and every fixture against it (unknown fields, wrong types and undeclared query params fail; missing required fields of a fixture are filled with samples). |
| `tests/test_contract.py`, `test_backend_routes.py` | Strictness of the fake, and a static check that every path, query key and body key the tools use is in the snapshot. |

Refresh the snapshot whenever the backend API changes (new or renamed routes, params or
response fields), from a checkout of backend `main` and its virtualenv:

```bash
cd <gymhub-backend checkout, at origin/main>
<backend venv>/bin/python <gymhub-ai>/gymhub-mcp/scripts/export_openapi.py . \
    <gymhub-ai>/gymhub-mcp/tests/contract/openapi.json
cd <gymhub-ai>/gymhub-mcp && python -m pytest -q
```

A failing test after a refresh is the point: it names the tool or fixture that no longer
matches the backend. Routes the backend declares without a response model (`List[dict]`)
are described by hand in `UNTYPED_RESPONSES`; a test fails once the backend types one so the
entry can be deleted.

## CI/CD

| Workflow | Trigger | Jobs |
|---|---|---|
| `.github/workflows/ci.yml` | PR to `main` only | `changes` (path filter), `commits` (PRs only), `test` (one call per changed package: ruff + pytest on Python 3.11, uv), `typecheck` (mypy on both packages, every PR; configuration and exclusions in each `mypy.ini`), `trivy-fs` (report only), `docker` (build + Trivy image scan, report only; only when the Dockerfile or requirements change), `ci-ok` (aggregator, the single required check) |
| `.github/workflows/release.yml` | tag `vX.Y.Z` | calls the org reusable `reusable-release-image.yml`: tag validation (no tests re-run), native amd64/arm64 builds with a blocking Trivy scan each, multi-arch manifest `ghcr.io/gymhub-org/gymhub-ai:X.Y.Z` + `:latest`, GitHub Release, Dokploy deploy |

The jobs are thin callers of the reusable workflows in `gymhub-org/.github` (pinned to a commit SHA;
see its `docs/ci-cd.md`). Nothing runs on pushes to `main`: `main` has a branch rule: pull request required, required check `ci-ok`, and branches must be up to date before merging.
A PR only runs the packages it touches; workflow changes run both. Actions are kept up to date by Dependabot (`.github/dependabot.yml`, weekly).

The image is built from the repo root (`ai-server/Dockerfile`, filtered by `.dockerignore`), runs as
uid 10001 and exposes a `/health` `HEALTHCHECK`. The release calls the Dokploy deploy webhook (`DOKPLOY_WEBHOOK_URL` repository secret) after publishing, so Dokploy pulls the new `:latest`. Images are multi-arch (linux/amd64 + linux/arm64; the VPS is ARM). Both test suites run in full in CI (no deselected tests); `gymhub-mcp` fixtures use dates relative to today so they never age out of the tools' look-back windows.
