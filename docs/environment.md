# Environment — gymhub-ai

## `ai-server/.env`

Copy from `ai-server/.env.example`.

| Variable | Description |
|---|---|
| `GEMINI_API_KEY` | Google AI Studio API key — server returns 503 on `/chat` if missing |
| `GEMINI_MODEL` | Model ID (code default: `gemini-2.0-flash`; the deployment uses `gemini-2.5-flash`) |
| `SECRET_KEY` | Same JWT signing key as the backend — must match exactly |
| `BACKEND_URL` | **Required.** URL of `gymhub-backend`: the ai-server reads/writes all data through it (chat history, memory, usage, profile, workouts) and never touches the database. Default `http://localhost:8000` for dev; in production it must point to the deployed backend |
| `FRONTEND_URL` | CORS allowed origin (default `http://localhost:5173`) |
| `MCP_SERVER_PATH` | Absolute path to `gymhub-mcp/server.py` (auto-detected relative to `ai-server/` in dev) |

## `gymhub-mcp`

It receives its variables injected by `ai-server` at subprocess spawn time (`GYMHUB_USER_ID`,
`GYMHUB_TOKEN`, `BACKEND_URL`, `AI_SERVER_URL`) and does not need its own `.env` file.

## Production (Dokploy)

Set the `ai-server` variables in the AI service environment in Dokploy.
