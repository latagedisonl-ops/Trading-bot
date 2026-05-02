"""
Telegram Bot Integration

Sends real-time trading alerts and provides manual override buttons.

Alert types:
  - Potential Signal   – SMC/ICT setup detected, not yet confirmed
  - Trade Executed     – order has been placed
  - TP/SL Hit          – trade closed with result
  - Daily Summary      – sent at 23:55 UTC

Commands:
  /status   – current balance, open trades, daily PnL
  /trades   – list open trades with close buttons
  /pause    – pause new trade execution
  /resume   – resume execution
"""

from __future__ import annotations

import asyncio
import logging
from typing import Optional

from backend.core.config import settings
from backend.models.trade import Signal, SignalType, Trade, TradeDirection, TradeStatus

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Emoji helpers
# ---------------------------------------------------------------------------

_DIR_EMOJI = {TradeDirection.LONG: "🟢 LONG", TradeDirection.SHORT: "🔴 SHORT"}
_STATUS_EMOJI = {
    TradeStatus.CLOSED_TP: "✅ TP HIT",
    TradeStatus.CLOSED_SL: "❌ SL HIT",
    TradeStatus.CLOSED_MANUAL: "🔧 MANUAL CLOSE",
    TradeStatus.OPEN: "📂 OPEN",
}


def _fmt_price(p: Optional[float], decimals: int = 5) -> str:
    if p is None:
        return "—"
    return f"{p:.{decimals}f}"


# ---------------------------------------------------------------------------
# TelegramBot
# ---------------------------------------------------------------------------

class TelegramBot:
    def __init__(self):
        self._token = settings.telegram.bot_token
        self._chat_id = settings.telegram.chat_id
        self._paused = False
        self._engine = None

        if not self._token:
            log.warning("Telegram token not set – notifications disabled")

        try:
            from telegram import (
                Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update,
            )
            from telegram.ext import (
                Application, CallbackQueryHandler, CommandHandler,
                ContextTypes,
            )
            self._bot = Bot(token=self._token) if self._token else None
            self._app = None
            self._tg_available = True
        except ImportError:
            log.warning("python-telegram-bot not installed – notifications disabled")
            self._bot = None
            self._tg_available = False

    def attach_engine(self, engine) -> None:
        self._engine = engine

    # ------------------------------------------------------------------
    # Notifications
    # ------------------------------------------------------------------

    async def send_potential_signal(self, signal: Signal) -> None:
        if not self._bot or signal.signal_type != SignalType.POTENTIAL:
            return
        direction = _DIR_EMOJI.get(signal.direction, signal.direction)
        text = (
            f"⚡ *POTENTIAL SIGNAL*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Strategy: `{signal.strategy}`\n"
            f"Entry: `{_fmt_price(signal.entry_price)}`\n"
            f"SL: `{_fmt_price(signal.suggested_sl)}`  "
            f"TP: `{_fmt_price(signal.suggested_tp)}`\n"
            f"Confidence: `{signal.confidence:.0%}`\n\n"
            f"_SMC:{signal.smc_score:.2f} · ICT:{signal.ict_score:.2f} · IND:{signal.indicator_score:.2f}_"
        )
        await self._send(text)

    async def send_confirmed_signal(self, signal: Signal) -> None:
        if not self._bot:
            return
        direction = _DIR_EMOJI.get(signal.direction, signal.direction)
        text = (
            f"🔔 *CONFIRMED SIGNAL*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Strategy: `{signal.strategy}`\n"
            f"Entry: `{_fmt_price(signal.entry_price)}`\n"
            f"SL: `{_fmt_price(signal.suggested_sl)}`  "
            f"TP: `{_fmt_price(signal.suggested_tp)}`\n"
            f"Confidence: `{signal.confidence:.0%}`"
        )
        await self._send(text)

    async def send_trade_executed(self, trade: Trade) -> None:
        if not self._bot:
            return

        if trade.status == TradeStatus.CLOSED_MANUAL:
            pnl_str = f"{trade.pnl:+.4f}" if trade.pnl is not None else "—"
            text = (
                f"🔧 *TRADE CLOSED (Manual)*\n\n"
                f"*{trade.symbol}*\n"
                f"Exit: `{_fmt_price(trade.exit_price)}`\n"
                f"PnL: `{pnl_str}`"
            )
            await self._send(text)
            return

        direction = _DIR_EMOJI.get(trade.direction, trade.direction)
        rr = f"{trade.rr_ratio:.1f}R" if trade.rr_ratio else "—"
        text = (
            f"🚀 *TRADE EXECUTED*\n\n"
            f"*{trade.symbol}* — {direction}\n"
            f"Entry: `{_fmt_price(trade.entry_price)}`\n"
            f"SL: `{_fmt_price(trade.stop_loss)}`  "
            f"TP: `{_fmt_price(trade.take_profit)}`\n"
            f"Size: `{trade.position_size}`  Risk: `{trade.risk_pct:.1f}%`  R:R: `{rr}`\n"
            f"Strategy: `{trade.strategy}`"
        )
        keyboard = self._close_button(trade.id)
        await self._send(text, reply_markup=keyboard)

    async def send_tp_sl_hit(self, trade: Trade) -> None:
        if not self._bot:
            return
        emoji = _STATUS_EMOJI.get(trade.status, "ℹ️")
        pnl_str = f"{trade.pnl:+.4f}" if trade.pnl is not None else "—"
        pnl_pct = f"({trade.pnl_pct:+.2f}%)" if trade.pnl_pct is not None else ""
        text = (
            f"{emoji}\n\n"
            f"*{trade.symbol}* — `{trade.direction}`\n"
            f"Entry: `{_fmt_price(trade.entry_price)}`  "
            f"Exit: `{_fmt_price(trade.exit_price)}`\n"
            f"PnL: `{pnl_str}` {pnl_pct}\n"
            f"Strategy: `{trade.strategy}`"
        )
        await self._send(text)

    async def send_daily_summary(self, pnl: float, pnl_pct: float, won: int, lost: int) -> None:
        if not self._bot:
            return
        wr = won / (won + lost) * 100 if (won + lost) > 0 else 0
        text = (
            f"📊 *DAILY SUMMARY*\n\n"
            f"PnL: `{pnl:+.4f}` ({pnl_pct:+.2f}%)\n"
            f"Trades: W`{won}` / L`{lost}` — WR `{wr:.0f}%`"
        )
        await self._send(text)

    # ------------------------------------------------------------------
    # Command handlers
    # ------------------------------------------------------------------

    async def _cmd_status(self, update, context) -> None:
        if not self._engine:
            await update.message.reply_text("Engine not initialised.")
            return
        open_trades = self._engine.get_open_trades()
        daily_pnl = self._engine._daily_pnl
        paused_str = "⏸ PAUSED" if self._paused else "▶️ RUNNING"
        text = (
            f"📡 *Bot Status*: {paused_str}\n"
            f"Open Trades: `{len(open_trades)}`\n"
            f"Daily PnL: `{daily_pnl:+.4f}`\n"
            f"Dry Run: `{settings.dry_run}`"
        )
        await update.message.reply_markdown(text)

    async def _cmd_trades(self, update, context) -> None:
        if not self._engine:
            await update.message.reply_text("Engine not initialised.")
            return
        from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        open_trades = self._engine.get_open_trades()
        if not open_trades:
            await update.message.reply_text("No open trades.")
            return
        for trade in open_trades:
            text = (
                f"*{trade.symbol}* {trade.direction}\n"
                f"Entry: `{_fmt_price(trade.entry_price)}`\n"
                f"SL: `{_fmt_price(trade.stop_loss)}`  TP: `{_fmt_price(trade.take_profit)}`"
            )
            kb = self._close_button(trade.id)
            await update.message.reply_markdown(text, reply_markup=kb)

    async def _cmd_pause(self, update, context) -> None:
        self._paused = True
        if self._engine:
            self._engine._running = False
        await update.message.reply_text("⏸ Bot paused. No new trades will be opened.")

    async def _cmd_resume(self, update, context) -> None:
        self._paused = False
        if self._engine:
            self._engine._running = True
        await update.message.reply_text("▶️ Bot resumed.")

    async def _handle_callback(self, update, context) -> None:
        query = update.callback_query
        await query.answer()
        data = query.data or ""
        if data.startswith("close:"):
            trade_id = data[6:]
            if self._engine:
                trade = await self._engine.manual_close(trade_id)
                if trade:
                    await query.edit_message_text(f"✅ Trade {trade_id[:8]} closed. PnL: {trade.pnl:+.4f}")
                    return
            await query.edit_message_text(f"⚠️ Could not close trade {trade_id[:8]}")

    # ------------------------------------------------------------------
    # Start polling
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if not self._tg_available or not self._token:
            log.info("Telegram bot disabled (no token)")
            return

        from telegram.ext import (
            Application, CallbackQueryHandler, CommandHandler,
        )

        self._app = Application.builder().token(self._token).build()
        self._app.add_handler(CommandHandler("status", self._cmd_status))
        self._app.add_handler(CommandHandler("trades", self._cmd_trades))
        self._app.add_handler(CommandHandler("pause", self._cmd_pause))
        self._app.add_handler(CommandHandler("resume", self._cmd_resume))
        self._app.add_handler(CallbackQueryHandler(self._handle_callback))

        log.info("Starting Telegram bot polling")
        await self._app.initialize()
        await self._app.start()
        await self._app.updater.start_polling(drop_pending_updates=True)

    async def stop(self) -> None:
        if self._app:
            await self._app.updater.stop()
            await self._app.stop()
            await self._app.shutdown()

    # ------------------------------------------------------------------
    # Internal send
    # ------------------------------------------------------------------

    async def _send(self, text: str, reply_markup=None) -> None:
        if not self._bot or not self._chat_id:
            return
        try:
            await self._bot.send_message(
                chat_id=self._chat_id,
                text=text,
                parse_mode="Markdown",
                reply_markup=reply_markup,
            )
        except Exception as exc:
            log.warning("Telegram send failed: %s", exc)

    def _close_button(self, trade_id: str):
        try:
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
            return InlineKeyboardMarkup(
                [[InlineKeyboardButton("🔴 Close Trade", callback_data=f"close:{trade_id}")]]
            )
        except ImportError:
            return None
