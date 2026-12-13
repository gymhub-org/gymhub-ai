# GymChat AI server. Build from the repository root so the MCP server is included:
#   docker build -f ai-server/Dockerfile .
# chat.py spawns ../gymhub-mcp/server.py, so both folders keep their relative layout.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

COPY ai-server/requirements.txt ai-server/requirements.txt
RUN pip install -r ai-server/requirements.txt

COPY ai-server/ ai-server/
COPY gymhub-mcp/ gymhub-mcp/

RUN useradd --create-home --uid 10001 app
USER app

WORKDIR /app/ai-server
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
