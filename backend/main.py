"""
Alpha Bot – Application Entry Point

Starts:
  1. FastAPI HTTP / WebSocket server
  2. Trading engine (async loop)
  3. Telegram bot (async polling)
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from contextlib import asynccontextmanager

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

from backend.core.config import settings
from backend.core.engine import TradingEngine
from backend.api.routes import router, set_engine, broadcast_event
from backend.telegram_bot.bot import TelegramBot

# ---------------------------------------------------------------------------
# Logging – write to stdout and to the persistent data volume
# ---------------------------------------------------------------------------

_data_dir = "data"
os.makedirs(_data_dir, exist_ok=True)

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler(os.path.join(_data_dir, "alpha_bot.log"), encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Shared singletons
# ---------------------------------------------------------------------------

engine = TradingEngine()
telegram = TelegramBot()

# ---------------------------------------------------------------------------
# Lifespan (replaces deprecated @app.on_event)
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(_app: FastAPI):
    log.info("=" * 60)
    log.info("  Alpha Bot v1.0.0  –  DRY_RUN=%s", settings.dry_run)
    log.info("=" * 60)

    engine.attach_telegram(telegram)
    engine.set_broadcast(broadcast_event)
    telegram.attach_engine(engine)
    set_engine(engine)

    tasks = [
        asyncio.create_task(engine.start(), name="trading_engine"),
        asyncio.create_task(telegram.start(), name="telegram_bot"),
    ]

    yield  # application runs here

    log.info("Alpha Bot shutting down…")
    await engine.stop()
    await telegram.stop()

    for task in tasks:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    log.info("Alpha Bot shut down cleanly")


# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Alpha Bot API",
    description="Multi-asset SMC/ICT automated trading system",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],   # tighten to your domain in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

# ---------------------------------------------------------------------------
# Dev server entry-point  (python -m backend.main)
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "backend.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=os.getenv("DEV", "false").lower() == "true",
        log_level=settings.log_level.lower(),
    )
