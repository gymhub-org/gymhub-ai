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
pip install -r requirements-dev.txt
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
docker run --rm -p 8000:8000 --env-file ai-server/.env gymhub-ai
curl http://localhost:8000/health
```

The container runs as uid 10001 and has a `HEALTHCHECK` on `/health`. Environment variables are
listed in [`docs/environment.md`](docs/environment.md) (`GEMINI_API_KEY`, `SECRET_KEY`,
`BACKEND_URL`, `FRONTEND_URL`, ...); never bake them into the image.
## Docs

| File | Contents |
|---|---|
| [`docs/architecture.md`](docs/architecture.md) | AI server and MCP tools |
| [`docs/environment.md`](docs/environment.md) | Environment variables |
| [`CLAUDE.md`](CLAUDE.md) | Working rules for coding agents |

## Branching and deploys

Trunk-based on `main`: short branches → pull request → `main`.

| Event | Workflow | What happens |
|---|---|---|
| Pull request to `main` | `ci.yml` | Conventional Commits lint, ruff + pytest only for the packages that changed, Trivy filesystem scan, and Docker build + Trivy image scan (report only) when the Dockerfile or requirements change; the `ci-ok` job aggregates them |
| Push (merge) to `main` | — | Nothing: `main` has a branch rule: pull request required, required check `ci-ok`, and branches must be up to date before merging |
| Tag `vX.Y.Z` on `main` | `release.yml` | No tests re-run (guaranteed by the branch rule), native amd64/arm64 builds with a blocking Trivy image scan each, publish `ghcr.io/gymhub-org/gymhub-ai:X.Y.Z` and `:latest` as one multi-arch manifest, GitHub Release with generated notes |

It then calls the Dokploy deploy webhook (`DOKPLOY_WEBHOOK_URL` repository secret) after publishing, so Dokploy pulls the new `:latest`. It sends a GitHub-style payload so the Dokploy deployment is titled `vX.Y.Z` instead of `NEW CHANGES`. Images are multi-arch (linux/amd64 + linux/arm64; the VPS is ARM).

### Cutting a release

```bash
git switch main && git pull
git tag v1.2.3          # plain semver, on a commit that is in main
git push origin v1.2.3
```

Bump rules are in [`CLAUDE.md`](CLAUDE.md). The first published package must be made public (or
Dokploy given a GHCR token) once.


## License

MIT
