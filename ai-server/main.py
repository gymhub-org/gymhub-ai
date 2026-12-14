import logging
import os

from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))

# Configure root logging so module loggers (e.g. tool-call traces in chat.py)
# are actually emitted. Honour LOG_LEVEL, defaulting to INFO.
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

from fastapi import FastAPI  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402

from chat import router as chat_router  # noqa: E402

# The AI server holds no database: chat history, memory and usage are owned by
# the backend and reached through its REST API (see backend_client).

app = FastAPI(title="GymHub AI Server")

FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")
origins = list({"http://localhost:5173", "http://127.0.0.1:5173", FRONTEND_URL})

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat_router)


@app.get("/")
async def root():
    return {"service": "GymChat AI", "status": "running", "docs": "/docs"}


@app.get("/health")
async def health():
    configured = bool(os.getenv("GEMINI_API_KEY"))
    return {
        "status": "ok",
        "service": "gymhub-ai",
        "model": os.getenv("GEMINI_MODEL", "gemini-2.0-flash") if configured else None,
        "version": os.getenv("APP_VERSION") or "dev",
        "commit": (os.getenv("GIT_COMMIT") or "local")[:7],
    }
