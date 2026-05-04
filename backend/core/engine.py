"""
Main trading engine.

Responsibilities:
  1. Coordinate data feed → strategy analysis → signal generation
  2. Register confirmed signals as pending entries (entry-level watcher)
  3. Trigger execution the moment price reaches the OB/FVG entry zone
  4. Apply risk management before sending orders
  5. Persist trades to DB
  6. Emit Telegram notifications
  7. Enforce daily drawdown kill-switch
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from backend.core.config import settings
from backend.core.broker import get_broker
from backend.data.feed import DataFeed
from backend.models.trade import (
    DailyPerformance, Signal, SignalType, Trade, TradeDirection,
    TradeStatus, SessionLocal, init_db,
)
from backend.risk.manager import RiskManager
from backend.strategies.signal_engine import SignalEngine

log = logging.getLogger(__name__)

# Entry tolerance per asset class – how close price must be to ideal_entry to trigger
_ENTRY_TOLERANCE: dict[str, float] = {
    "forex":  0.0005,   # 0.05% ≈ 5 pips on EURUSD
    "crypto": 0.0010,   # 0.10%
    "equity": 0.0020,   # 0.20%
}
_ENTRY_EXPIRY_HOURS = 4   # pending entries expire after this many hours

# Slippage buffer applied to the entry threshold so the trigger fires the
# moment price *reaches* the zone — not only when it lingers inside it.
# Expressed as a fraction of the asset-class tolerance.
_SLIPPAGE_BUFFER_FRAC = 0.5

# Approval window – confirmed signals that aren't accepted/rejected within
# this many minutes are silently dropped.
_APPROVAL_TIMEOUT_MIN = 30


class TradingEngine:
    def __init__(self):
        self._running = False
        self._feed = DataFeed()
        self._signal_engine = SignalEngine()
        self._risk = RiskManager()
        self._telegram = None             # injected after bot init
        self._broadcast: Optional[Callable] = None  # WebSocket broadcast callback
        self._daily_pnl: float = 0.0
        self._open_trades: Dict[str, Trade] = {}
        self._pending_entries: Dict[str, dict] = {}  # signal_id → pending entry info
        self._pending_approvals: Dict[str, dict] = {}  # signal_id → awaiting user accept/reject
        self._live_prices: Dict[str, float] = {}     # symbol → latest polled price

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        log.info("Alpha Bot engine starting (dry_run=%s)", settings.dry_run)
        init_db()
        self._running = True
        await asyncio.gather(
            self._main_loop(),
            self._monitor_open_trades(),
            self._entry_watcher(),
        )

    async def stop(self) -> None:
        log.info("Alpha Bot engine stopping")
        self._running = False

    def attach_telegram(self, telegram_bot) -> None:
        self._telegram = telegram_bot

    def set_broadcast(self, fn: Callable) -> None:
        self._broadcast = fn

    # ------------------------------------------------------------------
    # Main analysis loop (60-second cadence)
    # ------------------------------------------------------------------

    async def _main_loop(self) -> None:
        while self._running:
            try:
                await self._scan_all_symbols()
            except Exception as exc:
                log.exception("Error in main loop: %s", exc)
            await asyncio.sleep(60)

    async def _scan_all_symbols(self) -> None:
        cfg = settings.strategy
        symbols: List[tuple[str, str]] = []
        if cfg.enable_forex:
            symbols += [(s, "forex") for s in cfg.forex_pairs]
        if cfg.enable_crypto:
            symbols += [(s, "crypto") for s in cfg.crypto_pairs]
        if cfg.enable_equities:
            symbols += [(s, "equity") for s in cfg.equity_symbols]

        await asyncio.gather(
            *[self._analyse_symbol(sym, ac) for sym, ac in symbols],
            return_exceptions=True,
        )

    async def _analyse_symbol(self, symbol: str, asset_class: str) -> None:
        if self._is_daily_dd_breached():
            log.warning("Daily drawdown limit reached – no new trades")
            return
        if len(self._open_trades) >= settings.risk.max_open_trades:
            return
        # Skip symbols already waiting for entry or pending user approval
        if any(p["signal"].symbol == symbol for p in self._pending_entries.values()):
            return
        if any(p["signal"].symbol == symbol for p in self._pending_approvals.values()):
            return

        try:
            ohlcv = await self._feed.get_ohlcv(
                symbol, asset_class, settings.strategy.primary_tf, limit=200
            )
            if ohlcv is None or len(ohlcv) < 50:
                return

            signal = await self._signal_engine.analyse(ohlcv, symbol, asset_class)
            if signal is None:
                return

            self._persist_signal(signal)
            await self._maybe_broadcast("signal", _signal_dict(signal))

            if self._telegram:
                await self._telegram.send_potential_signal(signal)

            if signal.signal_type == SignalType.CONFIRMED and signal.confidence >= 0.6:
                await self._request_approval(signal, asset_class)

        except Exception as exc:
            log.exception("Error analysing %s: %s", symbol, exc)

    # ------------------------------------------------------------------
    # Telegram approval middleware – Accept / Reject before execution
    # ------------------------------------------------------------------

    async def _request_approval(self, signal: Signal, asset_class: str) -> None:
        """
        Hold a confirmed signal in `_pending_approvals` and dispatch a Telegram
        prompt with [✅ Accept] / [❌ Reject] inline buttons. No order is
        registered until the user explicitly accepts.
        """
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=_APPROVAL_TIMEOUT_MIN)
        self._pending_approvals[signal.id] = {
            "signal": signal,
            "asset_class": asset_class,
            "expires_at": expires_at,
        }
        log.info(
            "Awaiting Telegram approval: %s %s @ %.5f  expires=%s",
            signal.direction, signal.symbol, signal.entry_price,
            expires_at.strftime("%H:%M UTC"),
        )
        if self._telegram:
            await self._telegram.send_signal_approval(signal, expires_at)

    async def accept_signal(self, signal_id: str) -> Optional[Signal]:
        """User pressed ✅ Accept – move the signal to the entry watcher."""
        pending = self._pending_approvals.pop(signal_id, None)
        if not pending:
            return None
        signal: Signal = pending["signal"]
        await self._register_pending_entry(signal, pending["asset_class"])
        return signal

    async def reject_signal(self, signal_id: str) -> Optional[Signal]:
        """User pressed ❌ Reject – discard the signal."""
        pending = self._pending_approvals.pop(signal_id, None)
        if not pending:
            return None
        signal: Signal = pending["signal"]
        log.info("Signal rejected by user: %s %s", signal.direction, signal.symbol)
        return signal

    def get_pending_approvals(self) -> List[tuple]:
        return list(self._pending_approvals.items())

    async def _purge_expired_approvals(self) -> None:
        now = datetime.now(timezone.utc)
        for sig_id, pending in list(self._pending_approvals.items()):
            if now > pending["expires_at"]:
                signal: Signal = pending["signal"]
                self._pending_approvals.pop(sig_id, None)
                log.info(
                    "Approval expired (no Accept/Reject): %s %s",
                    signal.symbol, sig_id[:8],
                )
                if self._telegram:
                    await self._telegram.send_entry_cancelled(
                        signal, reason="approval timed out"
                    )

    # ------------------------------------------------------------------
    # Pending-entry registration
    # ------------------------------------------------------------------

    async def _register_pending_entry(self, signal: Signal, asset_class: str) -> None:
        tolerance = _ENTRY_TOLERANCE.get(asset_class, 0.001)
        expires_at = datetime.now(timezone.utc) + timedelta(hours=_ENTRY_EXPIRY_HOURS)

        self._pending_entries[signal.id] = {
            "signal": signal,
            "tolerance": tolerance,
            "expires_at": expires_at,
            "asset_class": asset_class,
        }
        log.info(
            "Pending entry: %s %s @ %.5f  tol=%.3f%%  expires=%s",
            signal.direction, signal.symbol, signal.entry_price,
            tolerance * 100, expires_at.strftime("%H:%M UTC"),
        )
        if self._telegram:
            await self._telegram.send_pending_entry(signal, expires_at)

    # ------------------------------------------------------------------
    # Entry-level watcher (3-second cadence, fast price polling)
    # ------------------------------------------------------------------

    async def _entry_watcher(self) -> None:
        """
        Polls live price every 3 s per pending entry and:
          - Fires execution the moment price *crosses* the entry threshold
            (asymmetric trigger with a slippage buffer so fast moves through
            the zone aren't missed between polls).
          - Cancels the entry if the structure level is violated (price moves
            too far through the OB in the wrong direction).
          - Discards entries that reach their 4-hour expiry.
          - Sweeps approval prompts that timed out.
        """
        while self._running:
            await asyncio.sleep(3)
            await self._purge_expired_approvals()
            for sig_id, pending in list(self._pending_entries.items()):
                if datetime.now(timezone.utc) > pending["expires_at"]:
                    log.info(
                        "Pending entry expired: %s %s",
                        pending["signal"].symbol, sig_id[:8],
                    )
                    self._pending_entries.pop(sig_id, None)
                    continue

                signal: Signal = pending["signal"]
                try:
                    price = await self._feed.get_price_now(
                        signal.symbol, pending["asset_class"]
                    )
                    if price is None:
                        continue
                    self._live_prices[signal.symbol] = price

                    entry = signal.entry_price
                    tol = pending["tolerance"]
                    is_long = signal.direction == TradeDirection.LONG
                    last_price = pending.get("last_price")
                    pending["last_price"] = price

                    # --- Structure-violation guard ---
                    # For a LONG we expect price to fall to the OB; if it falls
                    # *well below* the OB the zone is broken → cancel the entry.
                    # For a SHORT we expect price to rise to the OB; if it spikes
                    # *well above* it → cancel.
                    violation_buffer = tol * 5  # 5× tolerance = hard invalidation
                    if is_long and price < entry * (1 - violation_buffer):
                        self._pending_entries.pop(sig_id, None)
                        log.info(
                            "Entry cancelled (OB violated – long): %s  price=%.5f  ob=%.5f",
                            signal.symbol, price, entry,
                        )
                        if self._telegram:
                            await self._telegram.send_entry_cancelled(
                                signal, reason="OB violated – price closed below zone"
                            )
                        continue

                    if not is_long and price > entry * (1 + violation_buffer):
                        self._pending_entries.pop(sig_id, None)
                        log.info(
                            "Entry cancelled (OB violated – short): %s  price=%.5f  ob=%.5f",
                            signal.symbol, price, entry,
                        )
                        if self._telegram:
                            await self._telegram.send_entry_cancelled(
                                signal, reason="OB violated – price closed above zone"
                            )
                        continue

                    # --- Entry trigger (crossover + slippage buffer) ---
                    # LONG:  fire the moment price has fallen *to or below*
                    #        entry × (1 + buffer). The buffer absorbs slippage
                    #        and guarantees a fill if price spikes through the
                    #        zone between polls.
                    # SHORT: fire when price has risen *to or above*
                    #        entry × (1 - buffer).
                    slippage = tol * _SLIPPAGE_BUFFER_FRAC
                    if is_long:
                        threshold = entry * (1 + slippage)
                        triggered = price <= threshold
                        # Crossover: previous tick was above the threshold and
                        # this tick is at/below it → confirmed cross.
                        crossed = (
                            last_price is not None
                            and last_price > threshold
                            and price <= threshold
                        )
                    else:
                        threshold = entry * (1 - slippage)
                        triggered = price >= threshold
                        crossed = (
                            last_price is not None
                            and last_price < threshold
                            and price >= threshold
                        )

                    if triggered or crossed:
                        log.info(
                            "Entry triggered: %s %s  price=%.5f  target=%.5f  thr=%.5f  cross=%s",
                            signal.direction, signal.symbol, price, entry,
                            threshold, crossed,
                        )
                        self._pending_entries.pop(sig_id, None)

                        if (
                            not self._is_daily_dd_breached()
                            and len(self._open_trades) < settings.risk.max_open_trades
                        ):
                            signal.entry_price = round(price, 6)
                            await self._execute_trade(signal, pending["asset_class"])

                except Exception as exc:
                    log.debug("Entry watcher error [%s]: %s", signal.symbol, exc)

    # ------------------------------------------------------------------
    # Trade execution
    # ------------------------------------------------------------------

    async def _execute_trade(self, signal: Signal, asset_class: str) -> Optional[Trade]:
        broker = get_broker(asset_class)
        balance = await broker.get_balance()

        position_size, risk_amount = self._risk.calculate_position(
            balance=balance,
            entry=signal.entry_price,
            stop_loss=signal.suggested_sl,
            symbol=signal.symbol,
            asset_class=asset_class,
        )
        if position_size <= 0:
            log.warning("Position size zero for %s – skipping", signal.symbol)
            return None

        order = await broker.place_order(
            symbol=signal.symbol,
            direction=signal.direction,
            size=position_size,
            entry_price=signal.entry_price,
            stop_loss=signal.suggested_sl,
            take_profit=signal.suggested_tp,
        )

        rr = self._risk.calc_rr(signal.entry_price, signal.suggested_sl, signal.suggested_tp)

        trade = Trade(
            symbol=signal.symbol,
            asset_class=asset_class,
            direction=signal.direction,
            status=TradeStatus.OPEN,
            entry_price=signal.entry_price,
            stop_loss=signal.suggested_sl,
            take_profit=signal.suggested_tp,
            position_size=position_size,
            risk_amount=risk_amount,
            risk_pct=settings.risk.risk_per_trade_pct,
            rr_ratio=rr,
            strategy=signal.strategy,
            timeframe=signal.timeframe,
            broker_order_id=order.get("order_id"),
            is_dry_run=settings.dry_run,
        )

        self._persist_trade(trade)
        self._open_trades[trade.id] = trade

        log.info(
            "Trade opened: %s %s @ %.5f  SL=%.5f  TP=%.5f  size=%s",
            trade.direction, trade.symbol, trade.entry_price,
            trade.stop_loss, trade.take_profit, trade.position_size,
        )
        if self._telegram:
            await self._telegram.send_trade_executed(trade)
        await self._maybe_broadcast("trade_opened", _trade_dict(trade))
        return trade

    # ------------------------------------------------------------------
    # Open-trade monitor (checks SL/TP in dry-run mode every 10 s)
    # ------------------------------------------------------------------

    async def _monitor_open_trades(self) -> None:
        while self._running:
            await asyncio.sleep(10)
            if not settings.dry_run:
                continue  # broker handles SL/TP in live mode

            for trade in list(self._open_trades.values()):
                try:
                    price = await self._feed.get_current_price(
                        trade.symbol,
                        trade.asset_class if hasattr(trade, "asset_class") else "crypto",
                    )
                    if price is None:
                        continue
                    await self._check_exit(trade, price)
                except Exception as exc:
                    log.debug("Monitor error for %s: %s", trade.symbol, exc)

    async def _check_exit(self, trade: Trade, current_price: float) -> None:
        hit_tp = hit_sl = False
        if trade.direction == TradeDirection.LONG:
            hit_tp = current_price >= trade.take_profit
            hit_sl = current_price <= trade.stop_loss
        else:
            hit_tp = current_price <= trade.take_profit
            hit_sl = current_price >= trade.stop_loss

        if not (hit_tp or hit_sl):
            return

        exit_price = trade.take_profit if hit_tp else trade.stop_loss
        multiplier = 1 if trade.direction == TradeDirection.LONG else -1
        pnl = (exit_price - trade.entry_price) * multiplier * trade.position_size
        pnl_pct = (pnl / (trade.entry_price * trade.position_size)) * 100

        trade.exit_price = exit_price
        trade.pnl = round(pnl, 4)
        trade.pnl_pct = round(pnl_pct, 4)
        trade.status = TradeStatus.CLOSED_TP if hit_tp else TradeStatus.CLOSED_SL
        trade.closed_at = datetime.now(timezone.utc)
        self._daily_pnl += pnl

        self._update_trade(trade)
        self._open_trades.pop(trade.id, None)

        log.info(
            "Trade closed (%s): %s %s  pnl=%.4f (%.2f%%)",
            trade.status, trade.direction, trade.symbol, pnl, pnl_pct,
        )
        if self._telegram:
            await self._telegram.send_tp_sl_hit(trade)
        await self._maybe_broadcast("trade_closed", _trade_dict(trade))

    # ------------------------------------------------------------------
    # Kill-switch
    # ------------------------------------------------------------------

    def _is_daily_dd_breached(self) -> bool:
        # _daily_pnl is negative when losing; check absolute loss exceeds threshold
        # (threshold is capped at 5% of a notional $10k account when no balance known)
        threshold = 10_000 * settings.risk.max_daily_drawdown_pct / 100
        return self._daily_pnl < -threshold

    # ------------------------------------------------------------------
    # Manual override (Telegram / API)
    # ------------------------------------------------------------------

    async def force_trade(self, symbol: Optional[str] = None) -> Optional[Trade]:
        """
        Manual override – immediately execute a trade, ignoring the entry
        watcher and approval middleware.

        Resolution order:
          1. If a `symbol` is given, look for a pending approval or pending
             entry on that symbol and execute it at the current market price.
          2. If no symbol is given, execute the most recent pending approval.
          3. Otherwise return None.
        """
        if self._is_daily_dd_breached():
            log.warning("force_trade: daily drawdown breached – refusing")
            return None
        if len(self._open_trades) >= settings.risk.max_open_trades:
            log.warning("force_trade: max open trades reached – refusing")
            return None

        signal: Optional[Signal] = None
        asset_class: Optional[str] = None

        # 1) Pending approvals (preferred – the user is overriding the prompt).
        #    Iterate newest-first so a bare `/force_trade` picks the latest.
        for sig_id, pending in reversed(list(self._pending_approvals.items())):
            sig: Signal = pending["signal"]
            if symbol is None or sig.symbol == symbol:
                self._pending_approvals.pop(sig_id, None)
                signal, asset_class = sig, pending["asset_class"]
                break

        # 2) Pending entries (skip the watcher)
        if signal is None:
            for sig_id, pending in reversed(list(self._pending_entries.items())):
                sig = pending["signal"]
                if symbol is None or sig.symbol == symbol:
                    self._pending_entries.pop(sig_id, None)
                    signal, asset_class = sig, pending["asset_class"]
                    break

        if signal is None or asset_class is None:
            log.info("force_trade: no candidate signal found (symbol=%s)", symbol)
            return None

        # Re-price at the live market so the fill reflects reality
        live = await self._feed.get_price_now(signal.symbol, asset_class)
        if live:
            signal.entry_price = round(live, 6)

        log.info(
            "force_trade: overriding indicators – %s %s @ %.5f",
            signal.direction, signal.symbol, signal.entry_price,
        )
        return await self._execute_trade(signal, asset_class)

    async def manual_close(self, trade_id: str) -> Optional[Trade]:
        trade = self._open_trades.get(trade_id)
        if not trade:
            return None
        broker = get_broker(trade.asset_class)
        price = await self._feed.get_current_price(trade.symbol, trade.asset_class)
        await broker.close_order(trade.broker_order_id or "", trade.symbol)

        multiplier = 1 if trade.direction == TradeDirection.LONG else -1
        pnl = (price - trade.entry_price) * multiplier * trade.position_size
        trade.exit_price = price
        trade.pnl = round(pnl, 4)
        trade.status = TradeStatus.CLOSED_MANUAL
        trade.closed_at = datetime.now(timezone.utc)
        self._daily_pnl += pnl

        self._update_trade(trade)
        self._open_trades.pop(trade_id, None)

        if self._telegram:
            await self._telegram.send_trade_executed(trade)
        await self._maybe_broadcast("trade_closed", _trade_dict(trade))
        return trade

    def get_open_trades(self) -> List[Trade]:
        return list(self._open_trades.values())

    def get_pending_entries(self) -> List[tuple]:
        return list(self._pending_entries.items())  # [(signal_id, pending_dict), ...]

    async def get_live_price(self, symbol: str, asset_class: str) -> Optional[float]:
        """Fetch the current market price for a symbol on demand."""
        return await self._feed.get_price_now(symbol, asset_class)

    def get_live_prices(self) -> Dict[str, float]:
        """Return the latest prices polled by the entry watcher."""
        return dict(self._live_prices)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    async def _maybe_broadcast(self, event_type: str, data: dict) -> None:
        if self._broadcast:
            try:
                await self._broadcast(event_type, data)
            except Exception as exc:
                log.debug("Broadcast error: %s", exc)

    def _persist_signal(self, signal: Signal) -> None:
        with SessionLocal() as db:
            db.add(signal)
            db.commit()
            db.expunge(signal)

    def _persist_trade(self, trade: Trade) -> None:
        with SessionLocal() as db:
            db.add(trade)
            db.commit()

    def _update_trade(self, trade: Trade) -> None:
        with SessionLocal() as db:
            db.merge(trade)
            db.commit()


# ---------------------------------------------------------------------------
# Serialisation helpers for WebSocket broadcasts
# ---------------------------------------------------------------------------

def _signal_dict(s: Signal) -> dict:
    return {
        "id": s.id,
        "symbol": s.symbol,
        "asset_class": s.asset_class,
        "direction": s.direction,
        "signal_type": s.signal_type,
        "entry_price": s.entry_price,
        "suggested_sl": s.suggested_sl,
        "suggested_tp": s.suggested_tp,
        "confidence": s.confidence,
        "smc_score": s.smc_score,
        "ict_score": s.ict_score,
        "indicator_score": s.indicator_score,
        "strategy": s.strategy,
        "timeframe": s.timeframe,
        "notes": s.notes,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def _trade_dict(t: Trade) -> dict:
    return {
        "id": t.id,
        "symbol": t.symbol,
        "direction": t.direction,
        "status": t.status,
        "entry_price": t.entry_price,
        "stop_loss": t.stop_loss,
        "take_profit": t.take_profit,
        "pnl": t.pnl,
    }
