# MCP tools audit

Which `gymhub-backend` endpoints the assistant (the `gymhub-mcp` tools, and the AI chat itself) covers, which
it should cover, and which tools use outdated contracts.

- Backend read: `origin/main` at `30e18c8` (the table below was drawn at `c711fb0`; `/exercises/search` is the only endpoint added since) (OpenAPI snapshot `gymhub-mcp/tests/contract/openapi.json`, taken from `30e18c8`).
- Spec: `gymhub-dotgithub/docs/new-implementations/exercise-catalog.md` (sections 2.3, 2.5, phases 4b, 4c, 6).
- "Should" means: useful to a user chatting with a fitness assistant, safe without a screen, and not an
  admin or account-setup action. Root-only endpoints never go to the chat.

Legend: **Covered** (a tool exists), **Added** (missing and sensible, implemented on `feat/mcp-tools-catalog`),
**Later** (sensible, needs a product decision or a backend change first), **No** (reason given).

## 1. Endpoint coverage

### Analytics

| Endpoint | Tool | Verdict |
|---|---|---|
| `GET /analytics/summary` | `get_analytics_summary` | Covered |
| `GET /analytics/exercise-history/{id}` | `get_exercise_history` | Covered (set model since 1h) |
| `GET /analytics/weight-progress` | `get_weight_progress`, `predict_performance_trend` | Covered; unit fixed (section 2) |
| `GET /analytics/max-lifts` | `get_exercise_prs`, plan and overtraining tools | Covered |
| `GET /analytics/frequency` | `get_exercise_frequency` | Covered |
| `GET /analytics/muscle-balance` | `get_muscle_balance` | Covered |
| `GET /analytics/workout-frequency` | `get_workout_frequency` | Covered |
| `GET /analytics/volume-trend` | `get_volume_trend` | Covered; `volume_kind` added (section 2) |
| `GET /analytics/session-durations` | `get_session_durations` | Covered |

### Assistant and account

| Endpoint | Tool | Verdict |
|---|---|---|
| `GET`/`POST /assistant/memory` | `get_memories`, `save_memory` (through the ai-server) | Covered |
| `DELETE /assistant/memory/{id}` | none | Later: "forget X" needs an ai-server route first (the tools reach memory through `/chat/memory`) |
| `GET`/`POST`/`DELETE /assistant/history`, `GET /assistant/usage` | none | No: chat plumbing owned by the ai-server |
| `GET /auth/me` | `get_user_profile` | Covered; now also returns `locale` and `health_connected` |
| `PUT /auth/me` (height) | none | Later: "my height is 180" is plausible, low value; confirm first |
| `PUT /users/me/locale` | none | No: a Settings choice. The chat reads the locale and follows it (section 3); a one-off language request is a memory |
| `POST /auth/google`, `/auth/refresh`, `/auth/logout` | none | No: app sign-in |
| `GET /auth/health`, `/auth/health/callback`, `DELETE /auth/health` | none | No: OAuth flow, done in the app |
| `GET /auth/health/status` | `get_user_profile` (`health_connected`) | Covered through the profile |
| `POST /feedback/`, `GET /feedback/` | none | No: app form; the list is root-only |

### Catalog

| Endpoint | Tool | Verdict |
|---|---|---|
| `GET /exercises` | `list_exercises` | Covered; outdated (section 2) |
| `GET /exercises/resolve` | every tool that takes an exercise name | Covered |
| `GET /exercises/{id}` | none | **Added: `get_exercise_detail`** (muscles with roles, info, instructions, tracking type) |
| `GET /exercises/search` | none | **Added: `search_exercises`** (see section 4) |
| `GET /exercises/{id}/media` | `get_exercise_media` | Covered |
| `GET /exercises/unique` | none | No: legacy duplicate of the list |
| `GET /exercises/pending` | none | No: root-only (approve or merge Calendar names) |
| `POST /exercises`, `PUT`/`DELETE /exercises/{id}`, `/approve`, `/standardize`, `/cleanup-unused`, `/reset-all` | none | No: root-only |
| `GET /muscles` | `list_muscles` | Covered; outdated (section 2) |
| `POST`/`PUT`/`DELETE /muscles` | none | No: root-only |
| `POST /exercise-requests`, `GET /exercise-requests/my` | `request_exercise`, `get_my_exercise_requests` | Covered |
| `PUT`/`DELETE /exercise-requests/{id}` (own request) | none | Later: "cancel my request"; low value |
| `GET /exercise-requests`, `/approve`, `/reject`, `/admin-edit` | none | No: root-only |

### Workouts, weight, health

| Endpoint | Tool | Verdict |
|---|---|---|
| `GET /workouts`, `GET /workouts/{id}` | `get_workouts`, `get_workouts_in_period`, `get_workout_count_in_period`, `get_workout_detail` | Covered |
| `POST /workouts` | `create_workout` | Covered (set model since 1h) |
| `PUT /workouts/{id}` | `add_set_to_workout` | Covered for "add a set"; editing or removing a set or the title is Later |
| `DELETE /workouts/{id}` | none | Later: destructive; needs a confirm-first rule decided by the owner |
| `GET /workouts/cardio-pending`, `POST /workouts/sync-cardio-to-calendar` | `get_pending_cardio`, `sync_pending_cardio` | Covered |
| `POST /workouts/{id}/sync-health` | `sync_health_to_workout` | Covered |
| `GET /workouts/health-pending`, `POST /workouts/sync-health-bulk`, `/sync-health-create-missing` | none | Later: "which workouts lack health data" is plausible; bulk writes need confirmation |
| `GET /workouts/{id}/route` | none | Later: GPS route, depends on the cardio GPS research |
| `GET /workouts/calendars`, `POST /workouts/create-calendar`, `/set-calendar` | none | No: Calendar setup, done in the app |
| `GET /workouts/sync-all`, `/reformat-all`, `/reformat-last/{n}`, `/sync-gps-flags`, `/test-parse` | none | No: maintenance and diagnostics |
| `GET`/`POST /weight/`, `DELETE /weight/{id}` | `get_weight_logs`, `log_weight`, `delete_weight_log` | Covered |
| `GET /health/daily`, `/health/sleep` | `get_daily_health`, `get_sleep_logs` | Covered |
| `POST /health/sync`, `GET /health/sync-status` | none | Later: "sync my health data now" is plausible |
| `GET /health` | none | No: infrastructure ping |

## 2. Tools on outdated contracts

| Tool | What is outdated | Fix on this branch |
|---|---|---|
| `list_exercises`, `list_muscles` | Return the stored `name` and ignore `display_name` and `lang` | Return `display_name` (fallback `name`) for exercises and muscles, take an optional `lang` (`es`/`en`); the muscle filter matches either language |
| `generate_workout_plan` | Offers stored names to the model | Uses `display_name` |
| `request_exercise` | Finds the muscle by stored name only: an `en` user typing "chest" never matches a Spanish stored name | Matches stored name, `display_name` or slug |
| `get_user_profile` | Hides `locale` and `health_connected` | Returns both |
| `get_weight_progress` | Hard-codes `"unit": "kg"` although each point has its `metric` / `unit` (reps, seconds, ...) | Uses the backend's unit and metric |
| `get_volume_trend` | Presents the sum as plain kg; the backend marks `volume_kind` `load` (reps x weight) or `legacy` (historical estimate) | Passes `volume_kind` per session and says what it means |
| `get_workouts`, `get_workouts_in_period`, `get_workout_detail`, `get_exercise_prs`, analytics tools | Exercise names come from the nested `exercise` and from analytics rows, which carry only the stored name (no `display_name`) | **Backend gap**, not fixable in the tools without an extra catalog call per answer. Follow-up: add `display_name` to the nested exercise of a set and to `MaxLift` |
| `predict_performance_trend`, `analyze_performance_correlation`, `suggest_recovery_protocol`, `get_overtraining_risk_assessment` | Computed from `value` / `max_value`, which are kg for weighted exercises only | Not changed: results for non-weighted exercises are mixed units. Follow-up once the owner decides how trends work for reps and time |
| `create_workout`, `add_set_to_workout`, `get_exercise_history` | Set model | Done in 1h (`#21`) |
| `get_exercise_media`, all name-taking tools | Resolver | Done in 1c (`#20`) |

## 3. Language

- The backend picks the locale of a request as `?lang=`, then `users.locale`, then `Accept-Language`, then `en`.
  The MCP calls the backend with the user's token, so catalog names already come in the user's locale; the
  new optional `lang` argument only overrides it.
- The ai-server reads `locale` from `GET /auth/me` when a chat starts and puts it in the system prompt: answer
  in that language unless the user writes in another one. With no locale (`null`) the old rule stays
  (the user's language, Spanish by default).

## 4. Planned for the catalog phases

- **4c (search).** Merged in the backend as `GET /exercises/search` (`30e18c8`: every word must match a name or alias,
  accent- and case-insensitive; filters `muscle` (id or name) and `equipment`; the request locale ranks first).
  `search_exercises(query, muscle?, equipment?, lang?)` calls it with a limit of 20 and returns the hits with
  `display_name`, muscle, tracking type and the alias that matched, plus `total_matches` and `more_available`.
- **4b (Spanish translations).** No tool change: names arrive as `display_name` and instructions as
  `instructions_locale`; the tools already report both, and `lang` is only an override: the backend already ranks and
  translates by `?lang=`, then the user's locale. When 4a imports the library, `list_exercises` grows from
  about 100 to about 800 entries; if that proves too large for the model, group-only output (counts per muscle)
  is the fallback.
