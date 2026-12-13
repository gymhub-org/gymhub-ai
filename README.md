# gymhub-ai

AI service of **GymHub**, a personal fitness platform. Two components kept together because the
chat server spawns the MCP server by relative path:

- `ai-server/` — FastAPI service (Gemini) that streams chat answers over SSE.
- `gymhub-mcp/` — MCP server exposing the GymHub tools. Launched by `ai-server` as a subprocess.

Neither touches the database: all data goes through the `gymhub-backend` REST API with the user's JWT.

- Sibling repos in [`gymhub-org`](https://github.com/gymhub-org): `gymhub-backend`, `gymhub-frontend`.
- **Roadmap, status and project-wide docs:** <https://github.com/gymhub-org/.github>
  (`docs/roadmap.md`).

## Run locally

Python 3.11 (pydantic 2.11 has no Python 3.14 wheels).

```bash
cd ai-server
cp .env.example .env     # see docs/environment.md
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8001
```

## Test and lint

Use a separate venv per folder.

```bash
cd ai-server && ruff check . && python -m pytest -q     # 28 tests
cd gymhub-mcp && ruff check . && python -m pytest -q    # 51 pass, 7 known failures
```

## Docker

Build from the repo root (the image needs both folders):

```bash
docker build -f ai-server/Dockerfile -t gymhub-ai .
```

## Docs

| File | Contents |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | AI server and MCP tools |
| [`docs/environment.md`](docs/environment.md) | Environment variables |
| [`CLAUDE.md`](CLAUDE.md) | Working rules for coding agents |

## Branching and deploys

Trunk-based on `main`: short branches → pull request → `main`. Production deploys only on a semver
tag (CI/CD is pending).

## License

MIT
