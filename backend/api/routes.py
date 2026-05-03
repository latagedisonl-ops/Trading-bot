"""
FastAPI routes – REST + WebSocket for the React dashboard.

Endpoints:
  GET  /api/status              – engine health, balance, daily pnl
  GET  /api/trades              – all trades (with optional filters)
  GET  /api/trades/{id}         – single trade
  POST /api/trades/{id}/close   – manual close
  GET  /api/signals             – recent signals
  GET  /api/signals/{id}        – single signal full detail
  GET  /api/pending             – signals waiting to hit their entry zone
  GET  /api/performance         – daily performance records
  WS   /ws/live                 – real-time trade/signal/pending updates
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.core.config import settings
from backend.models.trade import DailyPerformance, Signal, Trade, TradeStatus, get_db

log = logging.getLogger(__name__)
router = APIRouter()

_engine = None


def set_engine(engine):
    global _engine
    _engine = engine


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
    timeframe: Optional[str]
    created_at: datetime
    closed_at: Optional[datetime]
    is_dry_run: bool

    class Config:
        from_attributes = True


class SignalOut(BaseModel):
    id: str
    symbol: str
    asset_class: str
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
    timeframe: Optional[str]
    notes: Optional[str]
    acted_on: bool = False
    created_at: datetime

    class Config:
        from_attributes = True


class PendingEntryOut(BaseModel):
    signal_id: str
    symbol: str
    asset_class: str
    direction: str
    entry_price: float
    suggested_sl: float
    suggested_tp: float
    confidence: float
    strategy: Optional[str]
    tolerance_pct: float
    expires_at: str


class StatusOut(BaseModel):
    engine_running: bool
    dry_run: bool
    balance: Optional[float]
    daily_pnl: float
    open_trades: int
    pending_entries: int
    total_signals_today: int
    version: str = "1.0.0"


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
    pending_count = len(_engine.get_pending_entries()) if _engine else 0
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
        pending_entries=pending_count,
        total_signals_today=0,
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


@router.post("/api/signals/{signal_id}/accept")
async def accept_signal(signal_id: str):
    """Approve a signal awaiting Telegram/UI confirmation."""
    if not _engine:
        raise HTTPException(503, "Engine not running")
    signal = await _engine.accept_signal(signal_id)
    if not signal:
        raise HTTPException(404, "Signal not pending approval (expired or already handled)")
    return {"status": "accepted", "signal_id": signal_id, "symbol": signal.symbol}


@router.post("/api/signals/{signal_id}/reject")
async def reject_signal(signal_id: str):
    """Discard a signal awaiting Telegram/UI confirmation."""
    if not _engine:
        raise HTTPException(503, "Engine not running")
    signal = await _engine.reject_signal(signal_id)
    if not signal:
        raise HTTPException(404, "Signal not pending approval (expired or already handled)")
    return {"status": "rejected", "signal_id": signal_id, "symbol": signal.symbol}


class ForceTradeRequest(BaseModel):
    symbol: Optional[str] = None


@router.post("/api/force_trade")
async def force_trade(payload: Optional[ForceTradeRequest] = None):
    """
    Manual override – immediately execute a trade, ignoring indicator
    confirmation. With no body or symbol the most recent pending-approval
    signal is used.
    """
    if not _engine:
        raise HTTPException(503, "Engine not running")
    symbol = payload.symbol if payload else None
    trade = await _engine.force_trade(symbol=symbol)
    if not trade:
        raise HTTPException(404, "No candidate signal to execute")
    return {
        "status": "executed",
        "trade_id": trade.id,
        "symbol": trade.symbol,
        "direction": trade.direction,
        "entry_price": trade.entry_price,
    }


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


@router.get("/api/signals/{signal_id}", response_model=SignalOut)
def get_signal(signal_id: str, db: Session = Depends(get_db)):
    signal = db.query(Signal).filter(Signal.id == signal_id).first()
    if not signal:
        raise HTTPException(404, "Signal not found")
    return signal


@router.get("/api/pending", response_model=List[PendingEntryOut])
def get_pending_entries():
    """Live list of confirmed signals waiting to hit their structure entry zone."""
    if not _engine:
        return []
    result = []
    for sig_id, p in _engine.get_pending_entries():
        s: Signal = p["signal"]
        result.append(PendingEntryOut(
            signal_id=sig_id,
            symbol=s.symbol,
            asset_class=p["asset_class"],
            direction=s.direction,
            entry_price=s.entry_price,
            suggested_sl=s.suggested_sl,
            suggested_tp=s.suggested_tp,
            confidence=s.confidence or 0.0,
            strategy=s.strategy,
            tolerance_pct=round(p["tolerance"] * 100, 3),
            expires_at=p["expires_at"].isoformat(),
        ))
    return result


@router.get("/api/performance", response_model=List[PerformanceOut])
def get_performance(days: int = 30, db: Session = Depends(get_db)):
    return (
        db.query(DailyPerformance)
        .order_by(DailyPerformance.date.desc())
        .limit(days)
        .all()
    )


@router.get("/api/price/{symbol}")
async def get_live_price(symbol: str, asset_class: str = "crypto"):
    """Return the latest market price for a symbol (used by signal detail modal)."""
    if not _engine:
        raise HTTPException(503, "Engine not running")
    price = await _engine.get_live_price(symbol, asset_class)
    if price is None:
        raise HTTPException(404, "Price not available")
    return {"symbol": symbol, "asset_class": asset_class, "price": price, "timestamp": datetime.utcnow().isoformat()}


@router.get("/api/health")
def health_check():
    return {"status": "ok", "timestamp": datetime.utcnow().isoformat()}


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
        self._connections.discard(ws) if hasattr(self._connections, "discard") else \
            self._connections.remove(ws) if ws in self._connections else None

    async def broadcast(self, message: Dict[str, Any]):
        text = json.dumps(message, default=str)
        dead = []
        for ws in list(self._connections):
            try:
                await ws.send_text(text)
            except Exception:
                dead.append(ws)
        for ws in dead:
            if ws in self._connections:
                self._connections.remove(ws)


ws_manager = ConnectionManager()


@router.websocket("/ws/live")
async def websocket_live(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            open_trades = _engine.get_open_trades() if _engine else []
            # get_pending_entries() returns [(sig_id, pending_dict), ...]
            pending = _engine.get_pending_entries() if _engine else []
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
                "pending_entries": [
                    {
                        "signal_id": sig_id,
                        "symbol": p["signal"].symbol,
                        "asset_class": p["asset_class"],
                        "direction": p["signal"].direction,
                        "entry_price": p["signal"].entry_price,
                        "suggested_sl": p["signal"].suggested_sl,
                        "suggested_tp": p["signal"].suggested_tp,
                        "confidence": p["signal"].confidence,
                        "strategy": p["signal"].strategy,
                        "tolerance_pct": round(p["tolerance"] * 100, 3),
                        "expires_at": p["expires_at"].isoformat(),
                    }
                    for sig_id, p in pending  # unpack (sig_id, pending_dict) tuples
                ],
                "live_prices": _engine.get_live_prices() if _engine else {},
                "daily_pnl": _engine._daily_pnl if _engine else 0.0,
            }
            await websocket.send_text(json.dumps(payload, default=str))
            await asyncio.sleep(5)
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)
    except Exception as exc:
        log.warning("WebSocket handler error: %s", exc)
        ws_manager.disconnect(websocket)


async def broadcast_event(event_type: str, data: Dict[str, Any]):
    """Called from engine to push live events (signals, trades) to the dashboard."""
    await ws_manager.broadcast({"type": event_type, **data})
