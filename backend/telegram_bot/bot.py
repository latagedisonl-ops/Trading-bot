"""
Telegram Bot Integration

Sends real-time trading alerts and provides manual override buttons.

Alert types:
  - ⚡ Potential Signal  – SMC/ICT setup detected, awaiting approval
  - 🔔 Auto Entry        – CONFIRMED signal (≥55%), registered without approval
  - 📩 Approval Required – high-potential signal (49-54%), awaiting Accept/Reject
  - 🚀 Trade Executed    – order has been placed
  - 🔴 Execution Failed  – broker/balance error, trade could not be placed
  - ⚖️  Breakeven Applied – SL moved to entry price after 1R profit
  - ✅/❌ TP/SL Hit       – trade closed with result
  - 📊 Daily Summary     – sent at 23:55 UTC

Approval workflow:
  CONFIRMED signals (≥55%) are auto-registered into the entry watcher without
  user approval. Signals with 49-54% confidence request approval via inline
  keyboard. Signals below 49% send a POTENTIAL notification (5-min cooldown).

Commands:
  /help         – list all commands
  /ping         – liveness check
  /live         – broker connectivity
  /status       – balance, open trades, daily PnL
  /trades       – open positions with close buttons
  /pending      – signals awaiting approval
  /force_trade  – manual override
  /pause        – pause new analysis (loops keep running)
  /resume       – resume analysis
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import timedelta
from typing import Optional

import httpx

from backend.core.config import settings
from backend.models.trade import Signal, SignalType, Trade, TradeDirection, TradeStatus

log = logging.getLogger(__name__)

_DIR_EMOJI = {TradeDirection.LONG: "🟢 LONG", TradeDirection.SHORT: "🔴 SHORT"}
_STATUS_EMOJI = {
    TradeStatus.CLOSED_TP:     "✅ TP HIT",
    TradeStatus.CLOSED_SL:     "❌ SL HIT",
    TradeStatus.CLOSED_MANUAL: "🔧 MANUAL CLOSE",
    TradeStatus.OPEN:          "📂 OPEN",
}

_HELP_TEXT = """
*Alpha Bot – Commands*

/ping         – liveness check and uptime
/live         – broker connectivity check
/status       – account balance, open trades, daily PnL
/trades       – list open positions with close buttons
/pending      – list signals awaiting your Accept/Reject
/force_trade  – override indicators and execute now
                  · `/force_trade` → uses most recent pending signal
                  · `/force_trade EUR_USD` → forces a specific symbol
/pause        – pause new trade analysis (engine keeps running)
/resume       – resume analysis
/help         – show this message
""".strip()


def _fmt(p: Optional[float], decimals: int = 5) -> str:
    return "—" if p is None else f"{p:.{decimals}f}"


def _fmt_uptime(seconds: float) -> str:
    td = timedelta(seconds=int(seconds))
    h, rem = divmod(td.seconds, 3600)
    m, s = divmod(rem, 60)
    parts = []
    if td.days:
        parts.append(f"{td.days}d")
    if h:
        parts.append(f"{h}h")
    parts.append(f"{m}m {s}s")
    return " ".join(parts)


class TelegramBot:
    def __init__(self) -> None:
        self._token = settings.telegram.bot_token
        self._chat_id = settings.telegram.chat_id
        self._paused = False
        self._engine = None
        self._start_time: float = time.monotonic()

        if not self._token:
            log.warning("Telegram token not set – notifications disabled")

        try:
            from telegram import Bot, InlineKeyboardButton, InlineKeyboardMarkup, Update
            from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes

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
    # Trading notifications
    # ------------------------------------------------------------------

    async def send_potential_signal(self, signal: Signal) -> None:
        if not self._bot:
            return
        direction = _DIR_EMOJI.get(signal.direction, signal.direction)
        emoji = "⚡" if signal.signal_type == SignalType.POTENTIAL else "🔔"
        text = (
            f"{emoji} *POTENTIAL SIGNAL*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Strategy: `{signal.strategy}`\n"
            f"Entry: `{_fmt(signal.entry_price)}`\n"
            f"SL: `{_fmt(signal.suggested_sl)}`  TP: `{_fmt(signal.suggested_tp)}`\n"
            f"Confidence: `{signal.confidence:.0%}`\n\n"
            f"_SMC:{signal.smc_score:.2f} · ICT:{signal.ict_score:.2f} · IND:{signal.indicator_score:.2f}_"
        )
        await self._send(text)

    async def send_auto_entry(self, signal: Signal) -> None:
        """CONFIRMED signal auto-registered into the entry watcher (≥55% confidence)."""
        if not self._bot:
            return
        direction = _DIR_EMOJI.get(signal.direction, signal.direction)
        # Import lazily to avoid circular dependency at module load
        from backend.core.engine import _get_zone_buffer_pct
        buf_pct = _get_zone_buffer_pct(
            getattr(signal, "asset_class", "forex"), signal.symbol
        )
        buf_abs = signal.entry_price * buf_pct
        zone_lo = _fmt(signal.entry_price - buf_abs)
        zone_hi = _fmt(signal.entry_price + buf_abs)
        text = (
            f"🔔 *CONFIRMED — AUTO ENTRY REGISTERED*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Strategy: `{signal.strategy}`\n"
            f"Entry zone: `{_fmt(signal.entry_price)}`\n"
            f"Buffer: `{zone_lo}` – `{zone_hi}` _(±{buf_pct*100:.3f}%)_\n"
            f"SL: `{_fmt(signal.suggested_sl)}`  TP: `{_fmt(signal.suggested_tp)}`\n"
            f"Confidence: `{signal.confidence:.0%}` _(auto-approved)_\n\n"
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
            f"Entry: `{_fmt(signal.entry_price)}`\n"
            f"SL: `{_fmt(signal.suggested_sl)}`  TP: `{_fmt(signal.suggested_tp)}`\n"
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
                f"Exit: `{_fmt(trade.exit_price)}`\n"
                f"PnL: `{pnl_str}`"
            )
            await self._send(text)
            return

        direction = _DIR_EMOJI.get(trade.direction, trade.direction)
        rr = f"{trade.rr_ratio:.1f}R" if trade.rr_ratio else "—"
        text = (
            f"🚀 *TRADE EXECUTED*\n\n"
            f"*{trade.symbol}* — {direction}\n"
            f"Entry: `{_fmt(trade.entry_price)}`\n"
            f"SL: `{_fmt(trade.stop_loss)}`  TP: `{_fmt(trade.take_profit)}`\n"
            f"Size: `{trade.position_size}`  Risk: `{trade.risk_pct:.1f}%`  R:R: `{rr}`\n"
            f"Strategy: `{trade.strategy}`"
        )
        await self._send(text, reply_markup=self._close_button(trade.id))

    async def send_execution_failed(self, signal: Signal, reason: str) -> None:
        """Notify user when a triggered entry fails to place an order."""
        if not self._bot:
            return
        direction = _DIR_EMOJI.get(signal.direction, signal.direction)

        # Detect known Binance numeric error codes in the reason string and append a hint.
        hint = ""
        import re as _re
        m = _re.search(r'"code"\s*:\s*(-?\d+)', reason)
        if m:
            hint_text = _binance_error_hint(int(m.group(1)))
            if hint_text:
                hint = f"\n\n💡 _{hint_text}_"

        text = (
            f"🔴 *EXECUTION FAILED*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Entry was: `{_fmt(signal.entry_price)}`\n"
            f"Reason: `{reason}`"
            f"{hint}"
        )
        await self._send(text)

    async def send_breakeven_applied(self, trade: Trade) -> None:
        """Notify user when SL is moved to breakeven after 1R."""
        if not self._bot:
            return
        direction = _DIR_EMOJI.get(trade.direction, trade.direction)
        text = (
            f"⚖️ *BREAKEVEN APPLIED*\n\n"
            f"*{trade.symbol}* — {direction}\n"
            f"SL moved to entry: `{_fmt(trade.entry_price)}`\n"
            f"_1R profit reached — position is now risk-free._"
        )
        await self._send(text)

    async def send_tp_sl_hit(self, trade: Trade) -> None:
        if not self._bot:
            return
        emoji = _STATUS_EMOJI.get(trade.status, "ℹ️")
        pnl_str = f"{trade.pnl:+.4f}" if trade.pnl is not None else "—"
        pnl_pct = f"({trade.pnl_pct:+.2f}%)" if trade.pnl_pct is not None else ""
        text = (
            f"{emoji}\n\n"
            f"*{trade.symbol}* — `{trade.direction}`\n"
            f"Entry: `{_fmt(trade.entry_price)}`  Exit: `{_fmt(trade.exit_price)}`\n"
            f"PnL: `{pnl_str}` {pnl_pct}\n"
            f"Strategy: `{trade.strategy}`"
        )
        await self._send(text)

    async def send_signal_approval(self, signal: Signal, expires_at) -> None:
        if not self._bot:
            return
        try:
            from telegram import InlineKeyboardButton, InlineKeyboardMarkup
        except ImportError:
            return

        direction = _DIR_EMOJI.get(signal.direction, signal.direction)
        expires_str = expires_at.strftime("%H:%M UTC")
        text = (
            f"📩 *NEW SIGNAL — APPROVAL REQUIRED*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Strategy: `{signal.strategy}`\n"
            f"Entry: `{_fmt(signal.entry_price)}`\n"
            f"SL: `{_fmt(signal.suggested_sl)}`\n"
            f"TP: `{_fmt(signal.suggested_tp)}`\n"
            f"Confidence: `{signal.confidence:.0%}`\n\n"
            f"_Reply with the buttons below before {expires_str}._"
        )
        keyboard = InlineKeyboardMarkup([[
            InlineKeyboardButton("✅ Accept", callback_data=f"accept:{signal.id}"),
            InlineKeyboardButton("❌ Reject", callback_data=f"reject:{signal.id}"),
        ]])
        await self._send(text, reply_markup=keyboard)

    async def send_pending_entry(
        self,
        signal: Signal,
        expires_at,
        buf_pct: float = 0.0003,
    ) -> None:
        if not self._bot:
            return
        direction   = _DIR_EMOJI.get(signal.direction, signal.direction)
        expires_str = expires_at.strftime("%H:%M UTC")
        buf_abs  = signal.entry_price * buf_pct
        zone_lo  = _fmt(signal.entry_price - buf_abs)
        zone_hi  = _fmt(signal.entry_price + buf_abs)
        text = (
            f"⏳ *WAITING FOR ENTRY*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Strategy: `{signal.strategy}`\n"
            f"Entry zone: `{_fmt(signal.entry_price)}`\n"
            f"Acceptance band: `{zone_lo}` – `{zone_hi}` _(±{buf_pct*100:.3f}%)_\n"
            f"SL: `{_fmt(signal.suggested_sl)}`  TP: `{_fmt(signal.suggested_tp)}`\n"
            f"Confidence: `{signal.confidence:.0%}`\n"
            f"_Expires at {expires_str}_"
        )
        await self._send(text)

    async def send_entry_cancelled(
        self,
        signal: Signal,
        reason: str,
        current_price: Optional[float] = None,
        slippage_pct: Optional[float] = None,
    ) -> None:
        if not self._bot:
            return
        direction = _DIR_EMOJI.get(signal.direction, signal.direction)
        slip_line = ""
        if current_price is not None and slippage_pct is not None:
            slip_line = (
                f"\nMarket price: `{_fmt(current_price)}`"
                f"  Drift: `{slippage_pct:.3f}%`"
            )
        text = (
            f"🚫 *ENTRY CANCELLED*\n\n"
            f"*{signal.symbol}* — {direction}\n"
            f"Reason: `{reason}`\n"
            f"Entry zone was: `{_fmt(signal.entry_price)}`"
            f"{slip_line}"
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

    async def _cmd_help(self, update, context) -> None:
        await update.message.reply_markdown(_HELP_TEXT)

    async def _cmd_ping(self, update, context) -> None:
        uptime = _fmt_uptime(time.monotonic() - self._start_time)
        mode   = "🟡 PAPER (DRY RUN)" if settings.dry_run else "🔴 LIVE"
        paused = "⏸ PAUSED" if (self._engine and self._engine._paused) else "▶️ RUNNING"
        text = (
            f"🏓 *Pong!*\n\n"
            f"Mode: `{mode}`\n"
            f"Status: `{paused}`\n"
            f"Uptime: `{uptime}`"
        )
        await update.message.reply_markdown(text)

    async def _cmd_live(self, update, context) -> None:
        await update.message.reply_text("🔍 Checking broker connections…")

        lines: list[str] = []

        if settings.broker.oanda_api_key:
            ok = await _ping_oanda()
            env = settings.broker.oanda_env.capitalize()
            lines.append(f"{'✅' if ok else '❌'} OANDA ({env}): {'connected' if ok else 'unreachable'}")
        else:
            lines.append("⚪ OANDA: not configured")

        if settings.broker.binance_api_key:
            ok, detail = await _ping_binance(testnet=settings.broker.binance_testnet)
            net = "Testnet" if settings.broker.binance_testnet else "Live"
            lines.append(f"{'✅' if ok else '❌'} Binance ({net}): {detail}")
        else:
            ok, detail = await _ping_binance(testnet=False)
            lines.append(f"{'✅' if ok else '❌'} Binance public API: {detail}")

        if settings.broker.alpaca_api_key:
            ok = await _ping_alpaca(paper=settings.broker.alpaca_paper)
            env = "Paper" if settings.broker.alpaca_paper else "Live"
            lines.append(f"{'✅' if ok else '❌'} Alpaca ({env}): {'connected' if ok else 'unreachable'}")
        else:
            lines.append("⚪ Alpaca: not configured")

        engine_ok = self._engine is not None and self._engine._running
        lines.append(f"{'✅' if engine_ok else '❌'} Trading engine: {'running' if engine_ok else 'stopped'}")

        text = "*🔌 Broker Connectivity*\n\n" + "\n".join(lines)
        await update.message.reply_markdown(text)

    async def _cmd_status(self, update, context) -> None:
        if not self._engine:
            await update.message.reply_text("Engine not initialised.")
            return
        open_trades = self._engine.get_open_trades()
        daily_pnl   = self._engine._daily_pnl
        paused_str  = "⏸ PAUSED" if self._engine._paused else "▶️ RUNNING"
        uptime      = _fmt_uptime(time.monotonic() - self._start_time)
        text = (
            f"📡 *Bot Status*: {paused_str}\n"
            f"Open Trades: `{len(open_trades)}`\n"
            f"Daily PnL: `{daily_pnl:+.4f}`\n"
            f"Dry Run: `{settings.dry_run}`\n"
            f"Uptime: `{uptime}`"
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
                f"Entry: `{_fmt(trade.entry_price)}`\n"
                f"SL: `{_fmt(trade.stop_loss)}`  TP: `{_fmt(trade.take_profit)}`"
            )
            await update.message.reply_markdown(text, reply_markup=self._close_button(trade.id))

    async def _cmd_pause(self, update, context) -> None:
        # Toggle the _paused flag only – do NOT stop the engine loops
        if self._engine:
            self._engine._paused = True
        await update.message.reply_text("⏸ Analysis paused. Engine loops still running; no new trades will be opened.")

    async def _cmd_resume(self, update, context) -> None:
        if self._engine:
            self._engine._paused = False
        await update.message.reply_text("▶️ Analysis resumed.")

    async def _cmd_pending(self, update, context) -> None:
        if not self._engine:
            await update.message.reply_text("Engine not initialised.")
            return
        pending = self._engine.get_pending_approvals()
        if not pending:
            await update.message.reply_text("No signals awaiting approval.")
            return
        for sig_id, p in pending:
            sig: Signal = p["signal"]
            await self.send_signal_approval(sig, p["expires_at"])

    async def _cmd_force_trade(self, update, context) -> None:
        if not self._engine:
            await update.message.reply_text("Engine not initialised.")
            return
        symbol = context.args[0] if context.args else None
        await update.message.reply_text(
            f"⚙️ Forcing trade{f' for {symbol}' if symbol else ''}…"
        )
        trade = await self._engine.force_trade(symbol=symbol)
        if not trade:
            await update.message.reply_text(
                "⚠️ No candidate signal to force. "
                "Wait for the next analysis cycle or check /pending."
            )
            return
        await update.message.reply_markdown(
            f"🚀 *Force-executed* `{trade.symbol}` {trade.direction} "
            f"@ `{_fmt(trade.entry_price)}`"
        )

    async def _handle_callback(self, update, context) -> None:
        query = update.callback_query
        await query.answer()
        data = query.data or ""

        if data.startswith("close:"):
            trade_id = data[len("close:"):]
            if self._engine:
                trade = await self._engine.manual_close(trade_id)
                if trade:
                    await query.edit_message_text(
                        f"✅ Trade {trade_id[:8]} closed. PnL: {trade.pnl:+.4f}"
                    )
                    return
            await query.edit_message_text(f"⚠️ Could not close trade {trade_id[:8]}")
            return

        if data.startswith("accept:"):
            sig_id = data[len("accept:"):]
            if not self._engine:
                await query.edit_message_text("⚠️ Engine not initialised.")
                return
            signal = await self._engine.accept_signal(sig_id)
            if not signal:
                await query.edit_message_text("⚠️ Signal expired or already handled.")
                return
            await query.edit_message_text(
                f"✅ *Accepted* — `{signal.symbol}` {signal.direction}\n"
                f"Watching for entry @ `{_fmt(signal.entry_price)}`",
                parse_mode="Markdown",
            )
            return

        if data.startswith("reject:"):
            sig_id = data[len("reject:"):]
            if not self._engine:
                await query.edit_message_text("⚠️ Engine not initialised.")
                return
            signal = await self._engine.reject_signal(sig_id)
            if not signal:
                await query.edit_message_text("⚠️ Signal expired or already handled.")
                return
            await query.edit_message_text(
                f"❌ *Rejected* — `{signal.symbol}` {signal.direction}\n"
                f"No order will be placed.",
                parse_mode="Markdown",
            )
            return

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if not self._tg_available or not self._token:
            log.info("Telegram bot disabled (no token configured)")
            return

        from telegram.ext import Application, CallbackQueryHandler, CommandHandler

        self._app = Application.builder().token(self._token).build()
        self._app.add_handler(CommandHandler("help",        self._cmd_help))
        self._app.add_handler(CommandHandler("ping",        self._cmd_ping))
        self._app.add_handler(CommandHandler("live",        self._cmd_live))
        self._app.add_handler(CommandHandler("status",      self._cmd_status))
        self._app.add_handler(CommandHandler("trades",      self._cmd_trades))
        self._app.add_handler(CommandHandler("pending",     self._cmd_pending))
        self._app.add_handler(CommandHandler("force_trade", self._cmd_force_trade))
        self._app.add_handler(CommandHandler("pause",       self._cmd_pause))
        self._app.add_handler(CommandHandler("resume",      self._cmd_resume))
        self._app.add_handler(CallbackQueryHandler(self._handle_callback))

        log.info("Starting Telegram bot polling")
        await self._app.initialize()
        await self._app.start()
        await self._app.updater.start_polling(drop_pending_updates=True)

        mode = "🟡 PAPER (DRY RUN)" if settings.dry_run else "🔴 LIVE TRADING"
        await self._send(
            f"🤖 *Alpha Bot online*\n\n"
            f"Mode: `{mode}`\n"
            f"Type /help for available commands."
        )

    async def stop(self) -> None:
        if self._app:
            try:
                await self._send("🛑 *Alpha Bot going offline.* Bye!")
            except Exception:
                pass
            await self._app.updater.stop()
            await self._app.stop()
            await self._app.shutdown()

    # ------------------------------------------------------------------
    # Internal helpers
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


# ---------------------------------------------------------------------------
# Broker ping helpers (used by /live command)
# ---------------------------------------------------------------------------

def _binance_error_hint(code: int) -> str:
    """Return a short, actionable hint for well-known Binance API error codes."""
    hints = {
        -2015: (
            "API key / IP / permissions mismatch. "
            "Check: (1) BINANCE_TESTNET matches the key's network (testnet keys ≠ mainnet keys), "
            "(2) key has Futures trading permission enabled in Binance settings, "
            "(3) server IP is whitelisted on the key (or whitelist is disabled)."
        ),
        -2014: "API key format invalid — check for extra spaces or truncation.",
        -1021: "Timestamp out of sync — server clock may need NTP sync.",
        -1022: "Signature mismatch — verify BINANCE_SECRET is correct.",
    }
    return hints.get(code, "")

async def _ping_oanda() -> bool:
    cfg = settings.broker
    base = (
        "https://api-fxpractice.oanda.com"
        if cfg.oanda_env == "practice"
        else "https://api-fxtrade.oanda.com"
    )
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(
                f"{base}/v3/accounts/{cfg.oanda_account_id}/summary",
                headers={"Authorization": f"Bearer {cfg.oanda_api_key}"},
            )
            return r.status_code == 200
    except Exception:
        return False


async def _ping_binance(testnet: bool = False) -> tuple[bool, str]:
    """
    Returns (ok, detail).  Uses an authenticated Futures balance request so
    that a wrong key, wrong network (testnet vs live), or missing Futures
    permission is caught here rather than at execution time.
    """
    import hashlib
    import hmac
    import time as _time

    cfg = settings.broker
    api_key = cfg.binance_api_key
    secret  = cfg.binance_secret

    base = (
        "https://testnet.binancefuture.com"
        if testnet
        else "https://fapi.binance.com"
    )

    if not api_key or not secret:
        # No credentials – fall back to unauthenticated connectivity check
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(f"{base}/fapi/v1/ping")
                ok = r.status_code == 200
                return ok, "reachable" if ok else "unreachable"
        except Exception:
            return False, "unreachable"

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            # Sync against Binance server time to avoid -1021 / -2015 from clock drift.
            try:
                st = await client.get(f"{base}/fapi/v1/time")
                server_ts = st.json().get("serverTime", int(_time.time() * 1000))
            except Exception:
                server_ts = int(_time.time() * 1000)

            recv_window = 10000
            params = f"timestamp={server_ts}&recvWindow={recv_window}"
            sig = hmac.new(
                secret.encode(), params.encode(), hashlib.sha256
            ).hexdigest()
            url = f"{base}/fapi/v2/balance?{params}&signature={sig}"
            headers = {"X-MBX-APIKEY": api_key}
            r = await client.get(url, headers=headers)
            if r.status_code == 200:
                return True, "authenticated"
            body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
            code = body.get("code", r.status_code)
            msg  = body.get("msg", r.text[:120])
            hint = _binance_error_hint(int(code))
            detail = f"error {code}: {msg}{(' — ' + hint) if hint else ''}"
            return False, detail
    except Exception as exc:
        return False, str(exc)[:120]


async def _ping_alpaca(paper: bool = True) -> bool:
    cfg = settings.broker
    base = (
        "https://paper-api.alpaca.markets"
        if paper
        else "https://api.alpaca.markets"
    )
    try:
        async with httpx.AsyncClient(timeout=5) as client:
            r = await client.get(
                f"{base}/v2/account",
                headers={
                    "APCA-API-KEY-ID":     cfg.alpaca_api_key,
                    "APCA-API-SECRET-KEY": cfg.alpaca_secret,
                },
            )
            return r.status_code == 200
    except Exception:
        return False
