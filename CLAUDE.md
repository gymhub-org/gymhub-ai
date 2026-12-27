# CLAUDE.md

Behavioral guidance for Claude Code. Reference docs live in `docs/`.

**Start here:** read the roadmap in
[`gymhub-org/.github/docs/roadmap.md`](https://github.com/gymhub-org/.github/blob/main/docs/roadmap.md)
before picking up work. It holds the current status, the ordered phases and the decisions already
taken; update it when a PR is merged.

---

## Project

**gymhub-ai** — GymHub's AI service: `ai-server/` (FastAPI + Gemini chat) and `gymhub-mcp/` (MCP server with the GymHub tools). Both reach data only through the `gymhub-backend` REST API and never touch the database. Both folders live here because `ai-server/chat.py` spawns `../gymhub-mcp/server.py`; keep their relative layout. Sibling repos: `gymhub-backend`, `gymhub-frontend`.

---

## Commands

```bash
# ai-server (build context is the repo root: ai-server/Dockerfile copies both folders)
cd ai-server
pip install -r requirements-dev.txt
uvicorn main:app --reload --port 8001
ruff check .
mypy
python -m pytest -q

# gymhub-mcp
cd gymhub-mcp
pip install -r requirements-dev.txt
ruff check .
mypy
python -m pytest -q
```

Use **Python 3.11** (the version in `ai-server/Dockerfile`): both folders pin `pydantic==2.11.10`, which has no Python 3.14 wheels. Use a separate venv per folder.

---

## Mandatory Post-Edit Verification

**Never finish a turn without running these:**

| File type | Command |
|---|---|
| `.py` | `ruff check .` inside the folder you edited — fix all issues before concluding |
| `.py` types | `mypy` inside the folder you edited |
| Behavior changes | `python -m pytest -q` inside that folder (`gymhub-mcp` has 7 known failures: tests that still expect old backend endpoints) |

If a check fails, investigate and fix autonomously — do not leave a failing state.

---

## Git Workflow

Trunk-based development on `main`.

- Every change — regardless of type or size — goes through a PR into `main`. No direct commits.
- Short-lived branches, prefix follows the commit type: `feat/`, `fix/`, `refactor/`, `chore/`, `docs/`, `perf/`, `style/`.
- Merges use `--no-ff` to preserve branch history. Never squash or rebase.
- Branches are deleted after merge.
- `main` is the only long-lived branch; versions are **semver tags only** (`vX.Y.Z`, no suffixes) on commits of `main`.
- CI (`.github/workflows/ci.yml`: lint, tests, Trivy fs, docker build without push when the image definition changes) runs only on PRs; merges to `main` run nothing, because `main` has a branch rule: pull request required, required check `ci-ok`, and branches must be up to date before merging.
- Pushing a tag runs `.github/workflows/release.yml` (no tests re-run): native amd64/arm64 builds, blocking Trivy image scan, push `ghcr.io/gymhub-org/gymhub-ai:X.Y.Z` and `:latest`, GitHub Release. It then calls the Dokploy deploy webhook (`DOKPLOY_WEBHOOK_URL` repository secret) after publishing, so Dokploy pulls the new `:latest`. Images are multi-arch (linux/amd64 + linux/arm64; the VPS is ARM).

---

## Versioning

Semantic Versioning (`MAJOR.MINOR.PATCH`), tagged on `main`:

| Change | Version bump |
|---|---|
| New feature, bug fix, chore, docs | patch |
| Significant refactor (restructures a core area) | minor (patch resets to 0) |
| Breaking change | major |

---

## Commit Style

**Conventional Commits:** `<type>(<scope>): <short description>`

| Type | When to use |
|---|---|
| `feat` | New feature |
| `fix` | Bug fix |
| `docs` | Documentation only |
| `style` | Formatting, no logic change |
| `refactor` | Restructure without behavior change |
| `test` | Adding or fixing tests |
| `chore` | Deps, config, tooling, CI |
| `perf` | Performance improvement |
| `revert` | Reverts a previous commit |

---

## Pull Request Structure

Every PR description must include:

```markdown
## Summary
- Bullet list of what changed and why.

## Test plan
- [ ] Specific thing to verify
```

Additional sections when relevant: **Screenshots** (UI changes), **Related Issues** (`Closes #123`).
Keep PRs small and focused.

---

## Key Conventions

- All docstrings and comments must be in **English**.
- SOLID principles and Clean Code are mandatory.
- Never hardcode secrets — read them from `.env` via `python-dotenv`.
- Never access the database: all data goes through the backend REST API with the end user's JWT.
- Pin every dependency to an exact version.
- Scopes for commits: `ai`, `mcp`, `auth`, `ci`.

---

## End-of-Session Checklist

- Update `docs/architecture.md` to reflect any new files, routes, components or modules added during the session.

---

## Reference Docs

| Doc | Purpose |
|---|---|
| `docs/architecture.md` | AI server and MCP server |
| `docs/environment.md` | Environment variables |
| [Roadmap](https://github.com/gymhub-org/.github/blob/main/docs/roadmap.md) | Status, phases, decisions log (org-wide) |
| [TODO](https://github.com/gymhub-org/.github/blob/main/docs/TODO.md) | Pending work by area (org-wide) |

