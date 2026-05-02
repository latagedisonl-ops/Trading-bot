"""
Main trading engine.

Responsibilities:
  1. Coordinate data feed → strategy analysis → signal generation
  2. Apply risk management before sending orders
  3. Persist trades to DB
  4. Emit Telegram notifications
  5. Enforce daily drawdown kill-switch
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, List, Optional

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


class TradingEngine:
    def __init__(self):
        self._running = False
        self._feed = DataFeed()
        self._signal_engine = SignalEngine()
        self._risk = RiskManager()
        self._telegram = None          # injected after bot init
        self._daily_pnl: float = 0.0
        self._open_trades: Dict[str, Trade] = {}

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
        )

    async def stop(self) -> None:
        log.info("Alpha Bot engine stopping")
        self._running = False

    def attach_telegram(self, telegram_bot) -> None:
        self._telegram = telegram_bot

    # ------------------------------------------------------------------
    # Main analysis loop
    # ------------------------------------------------------------------

    async def _main_loop(self) -> None:
        while self._running:
            try:
                await self._scan_all_symbols()
            except Exception as exc:
                log.exception("Error in main loop: %s", exc)
            await asyncio.sleep(60)    # scan every minute

    async def _scan_all_symbols(self) -> None:
        cfg = settings.strategy

        symbols: List[tuple[str, str]] = []
        if cfg.enable_forex:
            symbols += [(s, "forex") for s in cfg.forex_pairs]
        if cfg.enable_crypto:
            symbols += [(s, "crypto") for s in cfg.crypto_pairs]
        if cfg.enable_equities:
            symbols += [(s, "equity") for s in cfg.equity_symbols]

        tasks = [self._analyse_symbol(sym, ac) for sym, ac in symbols]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _analyse_symbol(self, symbol: str, asset_class: str) -> None:
        if self._is_daily_dd_breached():
            log.warning("Daily drawdown limit reached – no new trades")
            return

        if len(self._open_trades) >= settings.risk.max_open_trades:
            return

        try:
            ohlcv = await self._feed.get_ohlcv(symbol, asset_class, settings.strategy.primary_tf, limit=200)
            if ohlcv is None or len(ohlcv) < 50:
                return

            signal = await self._signal_engine.analyse(ohlcv, symbol, asset_class)
            if signal is None:
                return

            self._persist_signal(signal)

            if self._telegram:
                await self._telegram.send_potential_signal(signal)

            if signal.signal_type == SignalType.CONFIRMED and signal.confidence >= 0.6:
                await self._execute_trade(signal, asset_class)
        except Exception as exc:
            log.exception("Error analysing %s: %s", symbol, exc)

    # ------------------------------------------------------------------
    # Trade execution
    # ------------------------------------------------------------------

    async def _execute_trade(self, signal: Signal, asset_class: str) -> None:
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
            return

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

        log.info("Trade opened: %s %s @ %.5f  SL=%.5f TP=%.5f  size=%s",
                 trade.direction, trade.symbol, trade.entry_price,
                 trade.stop_loss, trade.take_profit, trade.position_size)

        if self._telegram:
            await self._telegram.send_trade_executed(trade)

    # ------------------------------------------------------------------
    # Open trade monitor (checks SL/TP in dry-run mode)
    # ------------------------------------------------------------------

    async def _monitor_open_trades(self) -> None:
        while self._running:
            await asyncio.sleep(10)
            if not settings.dry_run:
                continue   # broker handles SL/TP in live mode

            for trade_id, trade in list(self._open_trades.items()):
                try:
                    price = await self._feed.get_current_price(trade.symbol, trade.asset_class if hasattr(trade, 'asset_class') else "crypto")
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

        log.info("Trade closed (%s): %s %s  pnl=%.4f (%.2f%%)",
                 trade.status, trade.direction, trade.symbol, pnl, pnl_pct)

        if self._telegram:
            await self._telegram.send_tp_sl_hit(trade)

    # ------------------------------------------------------------------
    # Kill-switch
    # ------------------------------------------------------------------

    def _is_daily_dd_breached(self) -> bool:
        return self._daily_pnl < -(abs(self._daily_pnl) * settings.risk.max_daily_drawdown_pct / 100)

    # ------------------------------------------------------------------
    # Manual override (called from Telegram / API)
    # ------------------------------------------------------------------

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

        self._update_trade(trade)
        self._open_trades.pop(trade_id, None)

        if self._telegram:
            await self._telegram.send_trade_executed(trade)

        return trade

    def get_open_trades(self) -> List[Trade]:
        return list(self._open_trades.values())

    # ------------------------------------------------------------------
    # DB helpers
    # ------------------------------------------------------------------

    def _persist_signal(self, signal: Signal) -> None:
        with SessionLocal() as db:
            db.add(signal)
            db.commit()

    def _persist_trade(self, trade: Trade) -> None:
        with SessionLocal() as db:
            db.add(trade)
            db.commit()

    def _update_trade(self, trade: Trade) -> None:
        with SessionLocal() as db:
            db.merge(trade)
            db.commit()
