"""
Central configuration – reads from environment variables (populated via .env).
All values have sensible defaults so the system can start in dry-run mode
without any exchange credentials.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List


def _parse_symbol_overrides() -> Dict[str, float]:
    """
    Parse per-symbol buffer overrides from an env var.
    Format: ZONE_BUFFER_OVERRIDES="USD_JPY:0.0002,BTC/USDT:0.0030,XAU_USD:0.0020"
    Keys are normalised to upper-case with '/' replaced by '_'.
    """
    raw = os.getenv("ZONE_BUFFER_OVERRIDES", "")
    result: Dict[str, float] = {}
    for pair in raw.split(","):
        pair = pair.strip()
        if ":" not in pair:
            continue
        sym, val = pair.split(":", 1)
        try:
            result[sym.strip().replace("/", "_").upper()] = float(val.strip())
        except ValueError:
            pass
    return result


@dataclass
class BrokerConfig:
    # OANDA (Forex)
    oanda_account_id: str = os.getenv("OANDA_ACCOUNT_ID", "")
    oanda_api_key: str = os.getenv("OANDA_API_KEY", "")
    oanda_env: str = os.getenv("OANDA_ENV", "practice")  # "practice" | "live"

    # CCXT / Binance (Crypto)
    binance_api_key: str = os.getenv("BINANCE_API_KEY", "")
    binance_secret: str = os.getenv("BINANCE_SECRET", "")
    binance_testnet: bool = os.getenv("BINANCE_TESTNET", "true").lower() == "true"

    # Alpaca (Equities)
    alpaca_api_key: str = os.getenv("ALPACA_API_KEY", "")
    alpaca_secret: str = os.getenv("ALPACA_SECRET", "")
    alpaca_paper: bool = os.getenv("ALPACA_PAPER", "true").lower() == "true"



@dataclass
class RiskConfig:
    risk_per_trade_pct: float = float(os.getenv("RISK_PER_TRADE_PCT", "1.0"))   # % of balance
    max_open_trades: int = int(os.getenv("MAX_OPEN_TRADES", "5"))
    default_rr_ratio: float = float(os.getenv("DEFAULT_RR_RATIO", "2.0"))       # R:R
    max_daily_drawdown_pct: float = float(os.getenv("MAX_DAILY_DD_PCT", "5.0")) # kill-switch
    use_structure_sl: bool = os.getenv("USE_STRUCTURE_SL", "true").lower() == "true"


@dataclass
class StrategyConfig:
    # Which asset classes to trade
    enable_forex: bool = os.getenv("ENABLE_FOREX", "true").lower() == "true"
    enable_crypto: bool = os.getenv("ENABLE_CRYPTO", "true").lower() == "true"
    enable_equities: bool = os.getenv("ENABLE_EQUITIES", "false").lower() == "true"

    forex_pairs: List[str] = field(
        default_factory=lambda: os.getenv(
            "FOREX_PAIRS", "EUR_USD,GBP_USD,USD_JPY,XAU_USD"
        ).split(",")
    )
    crypto_pairs: List[str] = field(
        default_factory=lambda: os.getenv(
            "CRYPTO_PAIRS", "BTC/USDT,ETH/USDT,SOL/USDT"
        ).split(",")
    )
    equity_symbols: List[str] = field(
        default_factory=lambda: os.getenv(
            "EQUITY_SYMBOLS", "AAPL,TSLA,SPY"
        ).split(",")
    )

    # Timeframes (primary, confirmation)
    primary_tf: str = os.getenv("PRIMARY_TF", "H1")
    confirmation_tf: str = os.getenv("CONFIRM_TF", "M15")

    # ICT Killzone windows (UTC hours, inclusive)
    killzone_london_open: tuple = (7, 10)
    killzone_ny_open: tuple = (12, 15)
    killzone_asia: tuple = (0, 3)

    # SMC thresholds
    fvg_min_gap_pct: float = float(os.getenv("FVG_MIN_GAP_PCT", "0.05"))
    ob_lookback: int = int(os.getenv("OB_LOOKBACK", "20"))

    # Indicator settings
    rsi_period: int = 14
    rsi_oversold: float = 30.0
    rsi_overbought: float = 70.0
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    volume_profile_bins: int = 24


@dataclass
class ZoneBufferConfig:
    """
    Universal zone-buffer / tolerance system.

    Buffers are expressed as a *fraction of entry price* so they
    auto-scale across all assets without manual pip counting:

      0.0003 on EUR/USD  @ 1.0800  →  0.000324  ≈  3.2 pips
      0.0003 on USD/JPY  @ 150.685 →  0.045     ≈  4.5 JPY-pips
      0.0020 on BTC/USDT @ 79 177  →  158.35    ≈  $158
      0.0015 on XAU/USD  @ 2 340   →  3.51      ≈  $3.5

    Two separate thresholds are used:
      • zone_buffer_pct  – used by the entry-watcher (moderate, ongoing check)
      • max_slippage_pct – used at registration time only (hard cap / flash-crash guard)

    The registration check is intentionally lenient so that normal H1-candle
    latency or spread noise never causes a false cancellation.  The watcher
    check is tighter: it cancels the pending entry only when price has clearly
    moved past the structural zone.
    """

    # ── Per-asset-class zone buffers (fraction of entry price) ───────────────
    forex_pct:     float = float(os.getenv("ZONE_BUFFER_FOREX_PCT",     "0.0003"))
    crypto_pct:    float = float(os.getenv("ZONE_BUFFER_CRYPTO_PCT",    "0.0020"))
    equity_pct:    float = float(os.getenv("ZONE_BUFFER_EQUITY_PCT",    "0.0030"))
    commodity_pct: float = float(os.getenv("ZONE_BUFFER_COMMODITY_PCT", "0.0015"))
    index_pct:     float = float(os.getenv("ZONE_BUFFER_INDEX_PCT",     "0.0020"))

    # ── Registration-time hard cap ────────────────────────────────────────────
    # Cancel at registration only if price has moved MORE than this % from the
    # entry zone.  Protects against news spikes / flash crashes while allowing
    # normal execution latency and H1-candle drift.
    max_slippage_pct: float = float(os.getenv("MAX_SLIPPAGE_PCT", "0.0050"))

    # ── Per-symbol overrides ──────────────────────────────────────────────────
    # ZONE_BUFFER_OVERRIDES="USD_JPY:0.0002,BTC/USDT:0.0030,XAU_USD:0.0020"
    symbol_overrides: Dict[str, float] = field(default_factory=_parse_symbol_overrides)


@dataclass
class TelegramConfig:
    bot_token: str = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id: str = os.getenv("TELEGRAM_CHAT_ID", "")


@dataclass
class AppConfig:
    dry_run: bool = os.getenv("DRY_RUN", "true").lower() == "true"
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    db_url: str = os.getenv("DATABASE_URL", "sqlite:///./alpha_bot.db")
    api_host: str = os.getenv("API_HOST", "0.0.0.0")
    api_port: int = int(os.getenv("API_PORT", "8000"))
    secret_key: str = os.getenv("SECRET_KEY", "change-me-in-production")

    broker: BrokerConfig = field(default_factory=BrokerConfig)
    risk: RiskConfig = field(default_factory=RiskConfig)
    strategy: StrategyConfig = field(default_factory=StrategyConfig)
    telegram: TelegramConfig = field(default_factory=TelegramConfig)
    zone_buffer: ZoneBufferConfig = field(default_factory=ZoneBufferConfig)


# Singleton
settings = AppConfig()
