"""
Central configuration – reads from environment variables (populated via .env).
All values have sensible defaults so the system can start in dry-run mode
without any exchange credentials.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List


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

    # MEXC (Crypto – alternative to Binance)
    mexc_api_key: str = os.getenv("MEXC_API_KEY", "")
    mexc_secret: str = os.getenv("MEXC_SECRET", "")
    mexc_futures: bool = os.getenv("MEXC_FUTURES", "false").lower() == "true"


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


# Singleton
settings = AppConfig()
