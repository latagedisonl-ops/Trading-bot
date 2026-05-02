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

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

from backend.core.config import settings
from backend.core.engine import TradingEngine
from backend.api.routes import router, set_engine
from backend.telegram_bot.bot import TelegramBot

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

logging.basicConfig(
    level=getattr(logging, settings.log_level.upper(), logging.INFO),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler("alpha_bot.log", encoding="utf-8"),
    ],
)
log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(
    title="Alpha Bot API",
    description="Multi-asset SMC/ICT automated trading system",
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],    # tighten in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)

# ---------------------------------------------------------------------------
# Startup / shutdown
# ---------------------------------------------------------------------------

engine = TradingEngine()
telegram = TelegramBot()


@app.on_event("startup")
async def on_startup():
    log.info("=" * 60)
    log.info("  Alpha Bot v1.0.0  –  DRY_RUN=%s", settings.dry_run)
    log.info("=" * 60)

    engine.attach_telegram(telegram)
    telegram.attach_engine(engine)

    set_engine(engine)

    # Launch background tasks
    asyncio.create_task(engine.start(), name="trading_engine")
    asyncio.create_task(telegram.start(), name="telegram_bot")


@app.on_event("shutdown")
async def on_shutdown():
    await engine.stop()
    await telegram.stop()
    log.info("Alpha Bot shut down cleanly")


# ---------------------------------------------------------------------------
# Dev server entry-point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    uvicorn.run(
        "backend.main:app",
        host=settings.api_host,
        port=settings.api_port,
        reload=os.getenv("DEV", "false").lower() == "true",
        log_level=settings.log_level.lower(),
    )
