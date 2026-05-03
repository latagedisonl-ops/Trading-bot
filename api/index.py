"""
Vercel serverless entry point — REST API only.

Notes:
  - The background trading engine and Telegram bot require a persistent
    process; run them via Docker / Railway / VPS (see docker-compose.yml).
  - WebSocket /ws/live is not available in a serverless environment.
  - SQLite is written to /tmp (ephemeral per invocation). Wire up a
    persistent DB via the DATABASE_URL env var for production use.
"""
import sys
import os

# Make the project root importable so `backend.*` resolves correctly.
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.core.config import settings
from backend.api.routes import router
from backend.models.trade import init_db

init_db()

app = FastAPI(
    title="Alpha Bot API",
    description="Multi-asset SMC/ICT trading system — REST endpoints",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
