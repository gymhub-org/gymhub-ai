# GymChat AI server. Build from the repository root so the MCP server is included:
#   docker build -f ai-server/Dockerfile .
# chat.py spawns ../gymhub-mcp/server.py and both import ../shared, so the folders keep their relative layout.
FROM python:3.11-slim

# Build metadata reported by GET /health (set by release.yml).
ARG APP_VERSION=dev
ARG GIT_COMMIT=local

ENV APP_VERSION=$APP_VERSION \
    GIT_COMMIT=$GIT_COMMIT \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# Pick up Debian security fixes published after the base image was built (libc, openssl, zstd).
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dependencies first: this layer is cached until requirements.txt changes.
COPY ai-server/requirements.txt ai-server/requirements.txt
# setuptools and wheel are build-time tools, not runtime deps; their vendored copies carry CVEs.
RUN pip install --no-cache-dir -r ai-server/requirements.txt \
    && pip uninstall -y setuptools wheel

COPY ai-server/ ai-server/
COPY gymhub-mcp/ gymhub-mcp/
COPY shared/ shared/

# Fixed uid so volume permissions and Kubernetes-style runAsUser policies are predictable.
RUN useradd --create-home --uid 10001 app
USER 10001

WORKDIR /app/ai-server
EXPOSE 8000

# Stdlib only (the slim image has no curl). Fails on a non-2xx answer or a timeout.
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"]

# Runs behind Dokploy's Traefik: trust its X-Forwarded-* headers. No --reload in production.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
