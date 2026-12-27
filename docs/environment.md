# Environment — gymhub-ai

## `ai-server/.env`

Copy from `ai-server/.env.example`.

| Variable | Description |
|---|---|
| `GEMINI_API_KEY` | Google AI Studio API key — server returns 503 on `/chat` if missing |
| `GEMINI_MODEL` | Model ID (code default: `gemini-2.0-flash`; the deployment uses `gemini-2.5-flash`) |
| `CHAT_CARDS_ENABLED` | `true` lets the chat show cards (`card`/`status` SSE events and the card tools). Default off: the chat behaves as text only. Rollback switch of the feature. It covers **every** card (chart, weekly plan, record, workout summary, quick replies), so keep it off until the app draws them all |
| `SECRET_KEY` | Same JWT signing key as the backend — must match exactly |
| `BACKEND_URL` | **Required.** URL of `gymhub-backend`: the ai-server reads/writes all data through it (chat history, memory, usage, profile, workouts) and never touches the database. Default `http://localhost:8000` for dev; in production it must point to the deployed backend |
| `AI_URL` | Public/internal URL of this ai-server, used by `gymhub-mcp` to call back `/chat/memory` (default `http://localhost:<PORT>`). `AI_SERVER_URL` is **deprecated**: still read as a fallback for one release |
| `APP_VERSION` / `GIT_COMMIT` | Build args baked into the image by `release.yml`; shown by `GET /health` as `version` (default `dev`) and `commit` (7 chars, default `local`) |
| `FRONTEND_URL` | CORS allowed origin (default `http://localhost:5173`) |
| `MCP_SERVER_PATH` | Absolute path to `gymhub-mcp/server.py` (auto-detected relative to `ai-server/` in dev) |

## `gymhub-mcp`

It receives its variables injected by `ai-server` at subprocess spawn time (`GYMHUB_TOKEN`,
`BACKEND_URL`, `AI_URL`) and does not need its own `.env` file.

## Production (Dokploy)

Set the `ai-server` variables in the AI service environment in Dokploy.
