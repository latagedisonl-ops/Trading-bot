"""
FastAPI routes – REST + WebSocket for the React dashboard.

Endpoints:
  GET  /api/status              – engine health, balance, daily pnl
  GET  /api/trades              – all trades (with optional filters)
  GET  /api/trades/{id}         – single trade
  POST /api/trades/{id}/close   – manual close
  GET  /api/signals             – recent signals
  GET  /api/performance         – daily performance records
  POST /api/engine/start        – start trading engine
  POST /api/engine/stop         – stop trading engine
  GET  /api/config              – get runtime configuration
  POST /api/config              – update runtime configuration
  POST /api/config/dry-run      – toggle dry-run mode
  WS   /ws/live                 – real-time trade/signal updates
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.models.trade import (
    DailyPerformance, Signal, Trade, TradeStatus, get_db,
)

log = logging.getLogger(__name__)
router = APIRouter()

# Injected by main.py
_engine = None
_engine_task = None


def set_engine(engine):
    global _engine, _engine_task
    _engine = engine
    _engine_task = asyncio.ensure_future(asyncio.sleep(0))  # placeholder


# ------------------------------------------------------------------
# Pydantic response schemas
# ------------------------------------------------------------------

class TradeOut(BaseModel):
    id: str
    symbol: str
    asset_class: str
    direction: str
    status: str
    entry_price: float
    stop_loss: float
    take_profit: float
    position_size: float
    risk_pct: Optional[float]
    rr_ratio: Optional[float]
    exit_price: Optional[float]
    pnl: Optional[float]
    pnl_pct: Optional[float]
    strategy: Optional[str]
    created_at: datetime
    closed_at: Optional[datetime]
    is_dry_run: bool

    class Config:
        from_attributes = True


class SignalOut(BaseModel):
    id: str
    symbol: str
    direction: str
    signal_type: str
    entry_price: Optional[float]
    suggested_sl: Optional[float]
    suggested_tp: Optional[float]
    confidence: Optional[float]
    smc_score: Optional[float]
    ict_score: Optional[float]
    indicator_score: Optional[float]
    strategy: Optional[str]
    notes: Optional[str]
    created_at: datetime

    class Config:
        from_attributes = True


class StatusOut(BaseModel):
    engine_running: bool
    dry_run: bool
    balance: Optional[float]
    daily_pnl: float
    open_trades: int
    total_signals_today: int
    version: str = "1.0.0"
    risk_pct: float = 1.0
    max_open_trades: int = 5
    max_dd_pct: float = 5.0


class DryRunIn(BaseModel):
    enabled: bool


class ConfigRiskIn(BaseModel):
    risk_per_trade_pct: Optional[float] = None
    max_open_trades: Optional[int] = None
    default_rr_ratio: Optional[float] = None
    max_daily_drawdown_pct: Optional[float] = None


class ConfigStrategyIn(BaseModel):
    enable_forex: Optional[bool] = None
    enable_crypto: Optional[bool] = None
    enable_equities: Optional[bool] = None
    forex_pairs: Optional[List[str]] = None
    crypto_pairs: Optional[List[str]] = None
    primary_tf: Optional[str] = None
    fvg_min_gap_pct: Optional[float] = None


class ConfigIn(BaseModel):
    risk: Optional[ConfigRiskIn] = None
    strategy: Optional[ConfigStrategyIn] = None


class PerformanceOut(BaseModel):
    date: str
    pnl: float
    pnl_pct: float
    trades_total: int
    trades_won: int
    trades_lost: int
    win_rate: Optional[float]
    avg_rr: Optional[float]

    class Config:
        from_attributes = True


# ------------------------------------------------------------------
# REST endpoints
# ------------------------------------------------------------------

@router.get("/api/status", response_model=StatusOut)
async def get_status():
    open_count = len(_engine.get_open_trades()) if _engine else 0
    balance = None
    if _engine:
        try:
            from backend.core.broker import get_broker
            broker = get_broker("crypto")
            balance = await broker.get_balance()
        except Exception:
            balance = None

    return StatusOut(
        engine_running=_engine is not None and _engine._running,
        dry_run=settings.dry_run,
        balance=balance,
        daily_pnl=_engine._daily_pnl if _engine else 0.0,
        open_trades=open_count,
        total_signals_today=0,
        risk_pct=settings.risk.risk_per_trade_pct,
        max_open_trades=settings.risk.max_open_trades,
        max_dd_pct=settings.risk.max_daily_drawdown_pct,
    )


@router.get("/api/trades", response_model=List[TradeOut])
def get_trades(
    status: Optional[str] = None,
    symbol: Optional[str] = None,
    limit: int = 100,
    db: Session = Depends(get_db),
):
    q = db.query(Trade)
    if status:
        q = q.filter(Trade.status == status)
    if symbol:
        q = q.filter(Trade.symbol == symbol)
    return q.order_by(Trade.created_at.desc()).limit(limit).all()


@router.get("/api/trades/{trade_id}", response_model=TradeOut)
def get_trade(trade_id: str, db: Session = Depends(get_db)):
    trade = db.query(Trade).filter(Trade.id == trade_id).first()
    if not trade:
        raise HTTPException(404, "Trade not found")
    return trade


@router.post("/api/trades/{trade_id}/close")
async def manual_close_trade(trade_id: str):
    if not _engine:
        raise HTTPException(503, "Engine not running")
    trade = await _engine.manual_close(trade_id)
    if not trade:
        raise HTTPException(404, "Trade not found or already closed")
    return {"status": "closed", "trade_id": trade_id, "pnl": trade.pnl}


@router.get("/api/signals", response_model=List[SignalOut])
def get_signals(
    limit: int = 50,
    hours: int = 24,
    db: Session = Depends(get_db),
):
    since = datetime.utcnow() - timedelta(hours=hours)
    return (
        db.query(Signal)
        .filter(Signal.created_at >= since)
        .order_by(Signal.created_at.desc())
        .limit(limit)
        .all()
    )


@router.get("/api/performance", response_model=List[PerformanceOut])
def get_performance(days: int = 30, db: Session = Depends(get_db)):
    return (
        db.query(DailyPerformance)
        .order_by(DailyPerformance.date.desc())
        .limit(days)
        .all()
    )


@router.get("/api/health")
def health_check():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


# ------------------------------------------------------------------
# Engine control
# ------------------------------------------------------------------

@router.post("/api/engine/start")
async def start_engine():
    global _engine_task
    if not _engine:
        raise HTTPException(503, "Engine not initialised")
    if _engine._running:
        return {"status": "already_running"}
    _engine_task = asyncio.create_task(_engine.start(), name="trading_engine")
    log.info("Engine started via API")
    return {"status": "started"}


@router.post("/api/engine/stop")
async def stop_engine():
    if not _engine:
        raise HTTPException(503, "Engine not initialised")
    await _engine.stop()
    log.info("Engine stopped via API")
    return {"status": "stopped"}


# ------------------------------------------------------------------
# Runtime configuration
# ------------------------------------------------------------------

@router.get("/api/config")
def get_config():
    return {
        "dry_run": settings.dry_run,
        "risk": {
            "risk_per_trade_pct": settings.risk.risk_per_trade_pct,
            "max_open_trades": settings.risk.max_open_trades,
            "default_rr_ratio": settings.risk.default_rr_ratio,
            "max_daily_drawdown_pct": settings.risk.max_daily_drawdown_pct,
        },
        "strategy": {
            "enable_forex": settings.strategy.enable_forex,
            "enable_crypto": settings.strategy.enable_crypto,
            "enable_equities": settings.strategy.enable_equities,
            "forex_pairs": settings.strategy.forex_pairs,
            "crypto_pairs": settings.strategy.crypto_pairs,
            "primary_tf": settings.strategy.primary_tf,
            "fvg_min_gap_pct": settings.strategy.fvg_min_gap_pct,
        },
    }


@router.post("/api/config")
def update_config(cfg: ConfigIn):
    if cfg.risk:
        r = cfg.risk
        if r.risk_per_trade_pct is not None:
            settings.risk.risk_per_trade_pct = r.risk_per_trade_pct
        if r.max_open_trades is not None:
            settings.risk.max_open_trades = r.max_open_trades
        if r.default_rr_ratio is not None:
            settings.risk.default_rr_ratio = r.default_rr_ratio
        if r.max_daily_drawdown_pct is not None:
            settings.risk.max_daily_drawdown_pct = r.max_daily_drawdown_pct

    if cfg.strategy:
        s = cfg.strategy
        if s.enable_forex is not None:
            settings.strategy.enable_forex = s.enable_forex
        if s.enable_crypto is not None:
            settings.strategy.enable_crypto = s.enable_crypto
        if s.enable_equities is not None:
            settings.strategy.enable_equities = s.enable_equities
        if s.forex_pairs is not None:
            settings.strategy.forex_pairs = s.forex_pairs
        if s.crypto_pairs is not None:
            settings.strategy.crypto_pairs = s.crypto_pairs
        if s.primary_tf is not None:
            settings.strategy.primary_tf = s.primary_tf
        if s.fvg_min_gap_pct is not None:
            settings.strategy.fvg_min_gap_pct = s.fvg_min_gap_pct

    log.info("Runtime config updated via API")
    return {"status": "updated"}


@router.post("/api/config/dry-run")
def set_dry_run(body: DryRunIn):
    settings.dry_run = body.enabled
    log.info("dry_run set to %s via API", body.enabled)
    return {"status": "updated", "dry_run": settings.dry_run}


# ------------------------------------------------------------------
# WebSocket – live updates
# ------------------------------------------------------------------

class ConnectionManager:
    def __init__(self):
        self._connections: List[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._connections.append(ws)

    def disconnect(self, ws: WebSocket):
        self._connections.remove(ws)

    async def broadcast(self, message: Dict[str, Any]):
        text = json.dumps(message, default=str)
        dead = []
        for ws in self._connections:
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._connections.remove(ws)


ws_manager = ConnectionManager()


@router.websocket("/ws/live")
async def websocket_live(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            # Send a heartbeat with live trade state every 5 seconds
            open_trades = _engine.get_open_trades() if _engine else []
            payload = {
                "type": "heartbeat",
                "timestamp": datetime.utcnow().isoformat(),
                "open_trades": [
                    {
                        "id": t.id,
                        "symbol": t.symbol,
                        "direction": t.direction,
                        "entry_price": t.entry_price,
                        "pnl": t.pnl,
                        "status": t.status,
                    }
                    for t in open_trades
                ],
                "daily_pnl": _engine._daily_pnl if _engine else 0.0,
            }
            await websocket.send_text(json.dumps(payload, default=str))
            await asyncio.sleep(5)
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


async def broadcast_event(event_type: str, data: Dict[str, Any]):
    """Called from engine/telegram to push live events to dashboard."""
    await ws_manager.broadcast({"type": event_type, **data})
