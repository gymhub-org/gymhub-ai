"""Regenerate the backend OpenAPI snapshot used by the contract tests.

Run it with the Python interpreter of a gymhub-backend checkout (its dependencies must be
installed there), pointing at that checkout::

    cd <gymhub-backend checkout, at origin/main>
    <venv>/bin/python <gymhub-ai>/gymhub-mcp/scripts/export_openapi.py . \
        <gymhub-ai>/gymhub-mcp/tests/contract/openapi.json

The script only imports the FastAPI app and calls ``app.openapi()``; it never touches the
database or the network and writes nothing but the output file. The backend commit is
recorded in ``info["x-gymhub-backend-commit"]`` so a stale snapshot is easy to spot.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

# Throwaway values: importing the app must not need a real database or secrets.
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("SECRET_KEY", "openapi-export")
os.environ.setdefault("TESTING", "true")
os.environ.setdefault("HEALTH_TOKEN_ENCRYPTION_KEY", "kKfOPiVnQwK6Jqa2Z0jUq2uQ1vOe1m8m3mQ0tq2s5xk=")


def _commit(repo: Path) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    return out.stdout.strip() or "unknown"


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: export_openapi.py <backend-checkout> <output.json>")
    repo = Path(sys.argv[1]).resolve()
    output = Path(sys.argv[2])
    sys.path.insert(0, str(repo))
    os.chdir(repo)

    from app.main import app  # noqa: PLC0415 - needs sys.path set above

    schema = app.openapi()
    schema["info"]["x-gymhub-backend-commit"] = _commit(repo)
    output.write_text(json.dumps(schema, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{len(schema['paths'])} paths, {len(schema['components']['schemas'])} schemas -> {output}")


if __name__ == "__main__":
    main()
