import logging
import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

import settings  # noqa: E402  (reads the environment when called, so after load_dotenv)

# Configure root logging so module loggers (e.g. tool-call traces in chat.py)
# are actually emitted. Honour LOG_LEVEL, defaulting to INFO.
logging.basicConfig(
    level=settings.log_level(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import JSONResponse  # noqa: E402

from chat import router as chat_router  # noqa: E402
from messages import ApiError  # noqa: E402

# The AI server holds no database: chat history, memory and usage are owned by
# the backend and reached through its REST API (see backend_client).

app = FastAPI(title="GymHub AI Server")

FRONTEND_URL = settings.frontend_url()
origins = list({"http://localhost:5173", "http://127.0.0.1:5173", FRONTEND_URL})

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)


@app.exception_handler(ApiError)
async def api_error_with_code(request, exc: ApiError):
    """``detail`` in the request language plus the stable ``code`` (and ``params``) of the error."""
    body: dict[str, object] = {"detail": exc.detail, "code": exc.code}
    if exc.params:
        body["params"] = exc.params
    return JSONResponse(status_code=exc.status_code, content=body, headers=exc.headers)


@app.get("/")
async def root():
    return {"service": "GymChat AI", "status": "running", "docs": "/docs"}


@app.get("/health")
async def health():
    configured = bool(settings.gemini_api_key())
    return {
        "status": "ok",
        "service": "gymhub-ai",
        "model": settings.gemini_model() if configured else None,
        "version": settings.app_version(),
        "commit": settings.git_commit(),
    }
