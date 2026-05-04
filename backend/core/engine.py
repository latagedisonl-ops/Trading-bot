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
  8. Move SL to breakeven after 1R profit is reached

Confidence thresholds (signal_engine.py drives these):
  >= 0.55  CONFIRMED  → auto pending entry (no approval needed)
  >= 0.49  POTENTIAL  → Telegram approval prompt
  <  0.49  POTENTIAL  → notify only (5-minute cooldown per symbol)

Bugs fixed vs original:
  1. /pause now toggles _paused flag; loops never die.
  2. Entry-watcher exceptions escalated to ERROR + Telegram failure alert.
  3. BinanceBroker CCXT calls are now async (run_in_executor) – no event-loop blocking.
  4. POTENTIAL signals have a 5-minute per-symbol cooldown (no spam).
  5. CONFIRMED auto-entry at 0.55+; approval gate lowered to 0.49.
  6. send_pending_entry now passes actual asset-class tolerance.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional, Set

from backend.core.config import settings
from backend.core.broker import get_broker
from backend.data.feed import DataFeed
from backend.models.trade import (
    DailyPerformance, Signal, SignalType, Trade, TradeDirection,
    TradeStatus, SessionLocal, init_db,
)
from backend.risk.manager import RiskManager
from backend.strategies.signal_engine import (
    SignalEngine, _AUTO_ENTRY_THRESHOLD, _APPROVAL_THRESHOLD,
)

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

# Entry tolerance per asset class – used only for entry-trigger slippage calc.
# OB violation thresholds are now driven by ZoneBufferConfig (config.py).
_ENTRY_TOLERANCE: dict[str, float] = {
    "forex":     0.0003,
    "crypto":    0.0020,
    "equity":    0.0030,
    "commodity": 0.0015,
    "index":     0.0020,
}
_ENTRY_EXPIRY_HOURS           = 4
_SLIPPAGE_BUFFER_FRAC         = 0.5
_APPROVAL_TIMEOUT_MIN         = 30
_SIGNAL_COOLDOWN_SECS         = 300   # 5-min re-notification cooldown per symbol
_EXECUTION_FAIL_COOLDOWN_SECS = 300   # 5-min cooldown after failed order
_OB_VIOLATION_COOLDOWN_SECS   = 120   # 2-min cooldown after OB-violation cancel
# Watching violation = zone_buffer × this multiplier (tighter than registration cap)
_OB_WATCH_BUFFER_MULT         = 3


# ---------------------------------------------------------------------------
# Universal Zone-Buffer helpers
# ---------------------------------------------------------------------------

def _get_zone_buffer_pct(asset_class: str, symbol: str) -> float:
    """Return the buffer fraction for this asset, with per-symbol override support."""
    cfg = settings.zone_buffer
    key = symbol.replace("/", "_").upper()
    if key in cfg.symbol_overrides:
        return cfg.symbol_overrides[key]
    return {
        "forex":     cfg.forex_pct,
        "crypto":    cfg.crypto_pct,
        "equity":    cfg.equity_pct,
        "commodity": cfg.commodity_pct,
        "index":     cfg.index_pct,
    }.get(asset_class, cfg.forex_pct)


def _check_ob_violated(
    price: float,
    entry: float,
    is_long: bool,
    asset_class: str,
    symbol: str,
    registration: bool = False,
) -> tuple[bool, float, float]:
    """
    Returns (violated, slippage_abs, slippage_pct).

    ICT/SMC directional rules
    ─────────────────────────
    LONG  (OB = support):    violated when price crashes FAR BELOW zone.
    SHORT (OB = resistance): violated when price surges FAR ABOVE zone.

    The "better price" corollary is automatic:
      • LONG  with price slightly BELOW entry  = cheaper buy   → still OK
      • SHORT with price slightly ABOVE entry  = higher sell   → still OK

    Threshold selection
    ───────────────────
    registration=True  → hard cap (max_slippage_pct, e.g. 0.5 %).
        Prevents false cancellations caused by H1-candle latency, spread, or
        the brief gap between signal analysis and registration.
    registration=False → zone_buffer × _OB_WATCH_BUFFER_MULT (e.g. 3×).
        Tighter ongoing guard used by the entry-watcher every 3 seconds.
    """
    buf_pct = _get_zone_buffer_pct(asset_class, symbol)
    if registration:
        threshold_pct = settings.zone_buffer.max_slippage_pct
    else:
        threshold_pct = buf_pct * _OB_WATCH_BUFFER_MULT

    slippage_abs = price - entry                          # +ve = above entry
    slippage_pct = abs(slippage_abs / entry) * 100

    if is_long:
        violated = price < entry * (1.0 - threshold_pct)
    else:
        violated = price > entry * (1.0 + threshold_pct)

    return violated, slippage_abs, slippage_pct


class TradingEngine:
    def __init__(self):
        self._running = False
        self._paused  = False              # pause flag – loops keep running
        self._feed    = DataFeed()
        self._signal_engine = SignalEngine()
        self._risk    = RiskManager()
        self._telegram = None
        self._broadcast: Optional[Callable] = None
        self._daily_pnl: float = 0.0
        self._last_known_balance: float = 10_000.0   # updated after each get_balance() call
        self._open_trades:     Dict[str, Trade] = {}
        self._pending_entries:   Dict[str, dict] = {}
        self._pending_approvals: Dict[str, dict] = {}
        self._live_prices: Dict[str, float] = {}
        self._last_signal_notified: Dict[str, float] = {}   # symbol → monotonic time
        self._breakeven_applied: Set[str] = set()            # trade_id set
        self._execution_failed_at: Dict[str, float] = {}    # symbol → monotonic time of last exec failure
        self._ob_violated_at: Dict[str, float] = {}         # symbol → monotonic time of last OB violation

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
                if not self._paused:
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
        if any(p["signal"].symbol == symbol for p in self._pending_entries.values()):
            return
        if any(p["signal"].symbol == symbol for p in self._pending_approvals.values()):
            return

        now_mono = time.monotonic()
        if now_mono - self._execution_failed_at.get(symbol, 0.0) < _EXECUTION_FAIL_COOLDOWN_SECS:
            return
        if now_mono - self._ob_violated_at.get(symbol, 0.0) < _OB_VIOLATION_COOLDOWN_SECS:
            return

        try:
            # --- Primary timeframe (H1) ---
            ohlcv = await self._feed.get_ohlcv(
                symbol, asset_class, settings.strategy.primary_tf, limit=200
            )
            if ohlcv is None or len(ohlcv) < 50:
                return

            # --- Higher timeframe (H4) for structural bias ---
            ohlcv_htf = await self._feed.get_ohlcv(symbol, asset_class, "H4", limit=200)

            # --- Lower timeframe (M5) for entry precision ---
            ohlcv_ltf = await self._feed.get_ohlcv(symbol, asset_class, "M5", limit=200)

            # --- Correlated asset for Strategy A (SMT divergence) ---
            ohlcv_corr = await self._feed.get_correlated_ohlcv(symbol, asset_class)

            signal = await self._signal_engine.analyse(
                ohlcv, symbol, asset_class,
                ohlcv_htf=ohlcv_htf,
                ohlcv_ltf=ohlcv_ltf,
                ohlcv_corr=ohlcv_corr,
            )
            if signal is None:
                return

            self._persist_signal(signal)
            await self._maybe_broadcast("signal", _signal_dict(signal))

            if signal.confidence >= _AUTO_ENTRY_THRESHOLD:
                # CONFIRMED → auto pending entry, no approval needed.
                # Register first; only notify if the entry wasn't immediately
                # killed by the OB-violation preflight check.
                registered = await self._register_pending_entry(signal, asset_class)
                if registered and self._telegram:
                    await self._telegram.send_auto_entry(signal)

            elif signal.confidence >= _APPROVAL_THRESHOLD:
                # High potential → request Telegram approval
                if self._telegram:
                    await self._telegram.send_potential_signal(signal)
                await self._request_approval(signal, asset_class)

            else:
                # Low potential → notify with cooldown to prevent spam
                last = self._last_signal_notified.get(symbol, 0.0)
                if time.monotonic() - last >= _SIGNAL_COOLDOWN_SECS:
                    if self._telegram:
                        await self._telegram.send_potential_signal(signal)
                    self._last_signal_notified[symbol] = time.monotonic()

        except Exception as exc:
            log.exception("Error analysing %s: %s", symbol, exc)

    # ------------------------------------------------------------------
    # Telegram approval middleware
    # ------------------------------------------------------------------

    async def _request_approval(self, signal: Signal, asset_class: str) -> None:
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
        pending = self._pending_approvals.pop(signal_id, None)
        if not pending:
            return None
        signal: Signal = pending["signal"]
        self._last_signal_notified.pop(signal.symbol, None)  # reset cooldown
        await self._register_pending_entry(signal, pending["asset_class"])
        return signal

    async def reject_signal(self, signal_id: str) -> Optional[Signal]:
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
                log.info("Approval expired: %s %s", signal.symbol, sig_id[:8])
                if self._telegram:
                    await self._telegram.send_entry_cancelled(
                        signal, reason="approval timed out"
                    )

    # ------------------------------------------------------------------
    # Pending-entry registration
    # ------------------------------------------------------------------

    async def _register_pending_entry(self, signal: Signal, asset_class: str) -> bool:
        """
        Validate the signal zone and add to the pending-entry watch-list.
        Returns True if registered, False if the OB is already violated.

        Registration uses the lenient hard-cap threshold so that normal
        H1-candle latency, spread, and minor price drift never cause a
        false cancellation.  The entry-watcher then applies the tighter
        ongoing check every 3 seconds.
        """
        tolerance  = _ENTRY_TOLERANCE.get(asset_class, 0.0003)
        is_long    = signal.direction == TradeDirection.LONG
        buf_pct    = _get_zone_buffer_pct(asset_class, signal.symbol)

        # Prefer cached live price to avoid an extra API round-trip
        current_price = self._live_prices.get(signal.symbol)
        if current_price is None:
            try:
                current_price = await self._feed.get_price_now(signal.symbol, asset_class)
            except Exception:
                current_price = None

        if current_price is not None:
            violated, slip_abs, slip_pct = _check_ob_violated(
                current_price, signal.entry_price, is_long,
                asset_class, signal.symbol,
                registration=True,          # lenient hard-cap threshold
            )
            if violated:
                direction_word = "below" if is_long else "above"
                log.info(
                    "Skipping pending entry – OB violated at registration: "
                    "%s  price=%.5f  entry=%.5f  slippage=%.2f%%",
                    signal.symbol, current_price, signal.entry_price, slip_pct,
                )
                self._ob_violated_at[signal.symbol] = time.monotonic()
                if self._telegram:
                    await self._telegram.send_entry_cancelled(
                        signal,
                        reason=f"OB violated – price already outside zone at registration",
                        current_price=current_price,
                        slippage_pct=slip_pct,
                    )
                return False

        expires_at = datetime.now(timezone.utc) + timedelta(hours=_ENTRY_EXPIRY_HOURS)

        self._pending_entries[signal.id] = {
            "signal":      signal,
            "tolerance":   tolerance,
            "buf_pct":     buf_pct,
            "expires_at":  expires_at,
            "asset_class": asset_class,
        }
        log.info(
            "Pending entry: %s %s @ %.5f  buf=%.4f%%  expires=%s",
            signal.direction, signal.symbol, signal.entry_price,
            buf_pct * 100, expires_at.strftime("%H:%M UTC"),
        )
        if self._telegram:
            await self._telegram.send_pending_entry(signal, expires_at, buf_pct)
        return True

    # ------------------------------------------------------------------
    # Entry-level watcher (3-second cadence)
    # ------------------------------------------------------------------

    async def _entry_watcher(self) -> None:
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
                    if self._telegram:
                        await self._telegram.send_entry_cancelled(
                            pending["signal"], reason="entry window expired (4h)"
                        )
                    continue

                signal: Signal = pending["signal"]
                try:
                    price = await self._feed.get_price_now(
                        signal.symbol, pending["asset_class"]
                    )
                    if price is None:
                        continue
                    self._live_prices[signal.symbol] = price

                    entry   = signal.entry_price
                    tol     = pending["tolerance"]
                    is_long = signal.direction == TradeDirection.LONG
                    last_price = pending.get("last_price")
                    pending["last_price"] = price

                    # ── Structure-violation guard (tighter than registration) ──
                    violated, slip_abs, slip_pct = _check_ob_violated(
                        price, entry, is_long,
                        pending["asset_class"], signal.symbol,
                        registration=False,     # zone_buffer × _OB_WATCH_BUFFER_MULT
                    )
                    if violated:
                        self._pending_entries.pop(sig_id, None)
                        self._ob_violated_at[signal.symbol] = time.monotonic()
                        direction_word = "below" if is_long else "above"
                        log.info(
                            "Entry cancelled (OB violated – %s): %s  price=%.5f  entry=%.5f  slip=%.2f%%",
                            "long" if is_long else "short", signal.symbol,
                            price, entry, slip_pct,
                        )
                        if self._telegram:
                            reason = (
                                "OB violated – price closed below zone"
                                if is_long else
                                "OB violated – price closed above zone"
                            )
                            await self._telegram.send_entry_cancelled(
                                signal, reason=reason,
                                current_price=price, slippage_pct=slip_pct,
                            )
                        continue

                    # ── Entry trigger with slippage buffer ────────────────────
                    slippage = tol * _SLIPPAGE_BUFFER_FRAC
                    if is_long:
                        threshold = entry * (1 + slippage)
                        triggered = price <= threshold
                        crossed   = (last_price is not None
                                     and last_price > threshold
                                     and price <= threshold)
                    else:
                        threshold = entry * (1 - slippage)
                        triggered = price >= threshold
                        crossed   = (last_price is not None
                                     and last_price < threshold
                                     and price >= threshold)

                    if triggered or crossed:
                        log.info(
                            "Entry triggered: %s %s  price=%.5f  target=%.5f  cross=%s",
                            signal.direction, signal.symbol, price, entry, crossed,
                        )
                        self._pending_entries.pop(sig_id, None)

                        if (
                            not self._is_daily_dd_breached()
                            and len(self._open_trades) < settings.risk.max_open_trades
                        ):
                            signal.entry_price = round(price, 6)
                            trade = await self._execute_trade(signal, pending["asset_class"])
                            if trade is None:
                                # Execution failed – apply cooldown so main loop won't re-generate
                                # the same signal until the problem can be resolved
                                self._execution_failed_at[signal.symbol] = time.monotonic()

                except Exception as exc:
                    # Elevated to ERROR so it appears in production logs
                    log.error("Entry watcher error [%s]: %s", signal.symbol, exc, exc_info=True)
                    if self._telegram:
                        await self._telegram.send_execution_failed(
                            signal, f"Watcher error: {exc}"
                        )

    # ------------------------------------------------------------------
    # Trade execution
    # ------------------------------------------------------------------

    async def _execute_trade(self, signal: Signal, asset_class: str) -> Optional[Trade]:
        broker = get_broker(asset_class)
        try:
            balance = await broker.get_balance()
            self._last_known_balance = balance
        except Exception as exc:
            log.error("Broker get_balance failed for %s: %s", signal.symbol, exc)
            if self._telegram:
                await self._telegram.send_execution_failed(signal, f"Balance fetch failed: {exc}")
            return None

        position_size, risk_amount = self._risk.calculate_position(
            balance=balance,
            entry=signal.entry_price,
            stop_loss=signal.suggested_sl,
            symbol=signal.symbol,
            asset_class=asset_class,
        )
        if position_size <= 0:
            log.warning("Position size zero for %s – skipping", signal.symbol)
            if self._telegram:
                await self._telegram.send_execution_failed(
                    signal, "Position size calculated as zero (check balance / SL distance)"
                )
            return None

        try:
            order = await broker.place_order(
                symbol=signal.symbol,
                direction=signal.direction,
                size=position_size,
                entry_price=signal.entry_price,
                stop_loss=signal.suggested_sl,
                take_profit=signal.suggested_tp,
            )
        except Exception as exc:
            log.error("Broker place_order failed for %s: %s", signal.symbol, exc)
            if self._telegram:
                await self._telegram.send_execution_failed(signal, f"Order rejected: {exc}")
            return None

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
    # Open-trade monitor – SL/TP check (dry-run) + breakeven
    # ------------------------------------------------------------------

    async def _monitor_open_trades(self) -> None:
        while self._running:
            await asyncio.sleep(10)
            for trade in list(self._open_trades.values()):
                try:
                    price = await self._feed.get_current_price(
                        trade.symbol,
                        trade.asset_class if hasattr(trade, "asset_class") else "crypto",
                    )
                    if price is None:
                        continue

                    # Move SL to breakeven after 1R profit in all modes
                    await self._maybe_apply_breakeven(trade, price)

                    if settings.dry_run:
                        await self._check_exit(trade, price)

                except Exception as exc:
                    log.debug("Monitor error for %s: %s", trade.symbol, exc)

    async def _maybe_apply_breakeven(self, trade: Trade, price: float) -> None:
        if trade.id in self._breakeven_applied:
            return
        sl_dist = abs(trade.entry_price - trade.stop_loss)
        if sl_dist == 0:
            return

        reached_1r = False
        if trade.direction == TradeDirection.LONG:
            reached_1r = price >= trade.entry_price + sl_dist
        else:
            reached_1r = price <= trade.entry_price - sl_dist

        if not reached_1r:
            return

        old_sl = trade.stop_loss
        trade.stop_loss = trade.entry_price   # breakeven
        self._breakeven_applied.add(trade.id)
        self._update_trade(trade)
        log.info(
            "Breakeven applied: %s %s  SL %.5f → %.5f (entry)",
            trade.direction, trade.symbol, old_sl, trade.entry_price,
        )

        # In live mode, update the broker too
        if not settings.dry_run and trade.broker_order_id:
            try:
                broker = get_broker(trade.asset_class)
                await broker.modify_stop_loss(
                    trade.broker_order_id, trade.symbol, trade.entry_price
                )
            except Exception as exc:
                log.error("Failed to update broker SL to breakeven for %s: %s", trade.symbol, exc)

        if self._telegram:
            await self._telegram.send_breakeven_applied(trade)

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
        self._breakeven_applied.discard(trade.id)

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
        threshold = self._last_known_balance * settings.risk.max_daily_drawdown_pct / 100
        return self._daily_pnl < -threshold

    # ------------------------------------------------------------------
    # Manual override (Telegram / API)
    # ------------------------------------------------------------------

    async def force_trade(self, symbol: Optional[str] = None) -> Optional[Trade]:
        if self._is_daily_dd_breached():
            log.warning("force_trade: daily drawdown breached – refusing")
            return None
        if len(self._open_trades) >= settings.risk.max_open_trades:
            log.warning("force_trade: max open trades reached – refusing")
            return None

        signal: Optional[Signal] = None
        asset_class: Optional[str] = None

        for sig_id, pending in reversed(list(self._pending_approvals.items())):
            sig: Signal = pending["signal"]
            if symbol is None or sig.symbol == symbol:
                self._pending_approvals.pop(sig_id, None)
                signal, asset_class = sig, pending["asset_class"]
                break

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
        self._breakeven_applied.discard(trade_id)

        if self._telegram:
            await self._telegram.send_trade_executed(trade)
        await self._maybe_broadcast("trade_closed", _trade_dict(trade))
        return trade

    def get_open_trades(self) -> List[Trade]:
        return list(self._open_trades.values())

    def get_pending_entries(self) -> List[tuple]:
        return list(self._pending_entries.items())

    async def get_live_price(self, symbol: str, asset_class: str) -> Optional[float]:
        return await self._feed.get_price_now(symbol, asset_class)

    def get_live_prices(self) -> Dict[str, float]:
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
