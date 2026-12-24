# Refactor audit, 2026-12-24

Scope: `ai-server/` and `gymhub-mcp/` at `origin/main` `5c80025` (about 3,000 lines of source, 560+ MCP and 84
ai-server tests). Goal: modularization without changing behavior. Pass 1 is the ranked list below; items marked
**pass 1** are done in the PRs of this pass, the rest is the backlog for pass 2.

Pass 1 branches: `chore/mcp-openapi-snapshot-18a574c`, `refactor/mcp-split-read-tools`, `refactor/ai-split-chat`,
`refactor/config-modules` (stacked on the chat split: both touch `chat.py`) and `refactor/mcp-drop-unused-params`
(stacked on the read-tools split).

## Findings

### God modules

| File | Lines | What it mixes |
|---|---|---|
| `gymhub-mcp/read_tools.py` | 1052 | 29 read tools in one file: workouts, analytics, health, catalog, profile, and five "insight" tools (correlation, trend, recovery, overtraining, plan). The four insight tools are 70-105 lines each |
| `ai-server/chat.py` | 610 | Routes (chat, history, memory, usage), the SSE generator, the system prompt and its locale rule, backend data loading, the MCP-to-Gemini schema conversion, the MCP subprocess environment, rate-limit locking |
| `gymhub-mcp/server.py` | 543 | 38 wrappers and their Spanish docstrings; every wrapper is `return read_tools.x({...}, USER_ID, None)` |
| `gymhub-mcp/write_tools.py` | 255 | Workout writes, weight, memory (through the ai-server), cardio and health sync, exercise requests |

### Duplication

- **Backend client, twice.** `ai-server/backend_client.py` and `gymhub-mcp/backend_client.py` carry the same
  same-origin-redirect logic (about 15 lines) and the same `BACKEND_URL` reading. They differ on purpose in error
  handling (the AI server raises, the MCP returns `{"error": ...}`), so only the transport core is shared.
  Sharing needs a module both processes can import: the MCP server is a subprocess started by path, so this is a
  packaging decision, not a quick move.
- **`AI_URL` resolution** (`AI_URL`, then deprecated `AI_SERVER_URL`, then localhost) lives in `chat._build_mcp_env`
  and again in `write_tools._ai_url`.
- **The "try the backend, log, fall back" block** appears four times in `chat.py` (`_load_history`,
  `_load_memories`, `_load_locale`, `_load_recent_workouts`), each with its own `try/except Exception`.
- **Days handling.** `int(args.get("days", N))`, `_bounded_days` and `_days_cutoff_str` coexist in `read_tools.py`;
  some tools bound the window, some do not.

### Tool definition boilerplate

- 29 read tools take `(args, user_id, db)`; `user_id` and `db` are never read (the module docstring says they are
  kept for backward compatibility with the old database implementation). Every wrapper and about 300 test calls
  pass `USER_ID, None` through.
- Wrapper and tool must agree on argument names; `tests/test_server.py` checks it with an AST scan. A table-driven
  registration would remove the wrapper layer, but the Spanish docstrings are the model-facing schema, so this is a
  bigger redesign.

### Error handling

- Two conventions on purpose (AI server raises, MCP returns an envelope), 15 `except Exception` blocks in total.
  The MCP tools check `backend_client.is_error(...)` 40 times, each with the same two-line early return.
- `write_tools.save_memory` and `get_memories` call the ai-server with raw `httpx` instead of a client module, so
  they have their own timeout and error shape.

### Config reading

- 22 direct `os.environ` / `os.getenv` reads across the two folders; ai-server reads `BACKEND_URL` in two files,
  `GEMINI_MODEL` in two (`main.py`, `chat.py`), `GEMINI_API_KEY` in three places. `docs/environment.md` is the only
  list of them. The MCP process reads `GYMHUB_TOKEN` in `server.py` and again in `backend_client._headers`.

### Dead code, Fitbit, typing

- **Dead code:** a scan for functions defined but never referenced found none. The unused parameters are the
  `user_id` / `db` pair above.
- **Fitbit leftovers:** none in source. The only mentions are two tests asserting its absence
  (`test_contract.py`, `test_chat_helpers.py`); keep them.
- **Typing:** 139 functions, 20 without a return annotation (mostly FastAPI routes and test-facing helpers). Tool
  functions return bare `dict`; there is no shared envelope type. No type checker runs in CI.

## Ranking

| # | Item | Value | Risk | Pass |
|---|---|---|---|---|
| 1 | Split `read_tools.py` by domain behind a compatibility facade | High: biggest file, every tool change touches it | Low: moves only; the AST guard in `test_server.py` has to follow the real module | **1** |
| 2 | Split `chat.py` (prompt, data loading with one safe-get helper, MCP bridge) | High: the file that changes most | Low-medium: tests patch names on `chat`, so the generator and routes stay there | **1** |
| 3 | One `config.py` per process for env reads, including the `AI_URL` chain | Medium | Low if reads stay lazy (tests set env at runtime) | **1** |
| 4 | Drop the unused `user_id, db` parameters from the read tools | Medium: removes noise from 29 tools and 300 test calls | Low but wide (mechanical edit of tests) | **1** (follow-up: `GYMHUB_USER_ID` is still injected into the MCP subprocess and read by nobody) |
| 5 | Share the backend-client transport core between the two processes | Medium | Medium: packaging of a subprocess started by path | 2 |
| 6 | Wrappers generated from tool metadata (remove `server.py` boilerplate) | Medium | Medium-high: docstrings are the model-facing schema | 2 |
| 7 | `save_memory` / `get_memories` through a small ai-server client | Low | Low | 2 |
| 8 | Split `write_tools.py`; one `bounded_days` for every windowed tool | Low | Low | 2 |
| 9 | Typing: return annotations, a typed error envelope, mypy or pyright in CI | Medium | Low | 2 |
