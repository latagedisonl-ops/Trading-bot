"""
Data Feed

Provides OHLCV candles and current price quotes for all asset classes.

Strategy per mode:
  - Crypto (any mode)   : Binance public REST via CCXT (no API key required)
  - Forex  (live)       : OANDA REST v20 candles endpoint
  - Forex  (dry-run)    : Synthetic random-walk data (realistic base prices)
  - Equity (live)       : Alpaca Bars REST API
  - Equity (dry-run)    : Synthetic random-walk data

Results are cached for 55 seconds to avoid hammering APIs on repeated scans.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from typing import Optional

import httpx
import numpy as np
import pandas as pd

from backend.core.config import settings

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Timeframe mapping (internal string → exchange-specific string)
# ---------------------------------------------------------------------------

_TF_CCXT = {
    "M1": "1m", "M5": "5m", "M15": "15m", "M30": "30m",
    "H1": "1h", "H4": "4h", "D1": "1d", "W1": "1w",
}

_TF_OANDA = {
    "M1": "M1", "M5": "M5", "M15": "M15", "M30": "M30",
    "H1": "H1", "H4": "H4", "D1": "D", "W1": "W",
}

_TF_ALPACA = {
    "M1": "1Min", "M5": "5Min", "M15": "15Min", "M30": "30Min",
    "H1": "1Hour", "H4": "4Hour", "D1": "1Day",
}

# Realistic base prices used by the synthetic generator
_BASE_PRICES: dict[str, float] = {
    "EUR_USD": 1.0850, "GBP_USD": 1.2720, "USD_JPY": 150.50,
    "XAU_USD": 2050.0, "EUR/USD": 1.0850, "GBP/USD": 1.2720,
    "BTC/USDT": 45000.0, "ETH/USDT": 2800.0, "SOL/USDT": 120.0,
    "BNB/USDT": 380.0,  "XRP/USDT": 0.55,
    "AAPL": 185.0, "TSLA": 250.0, "SPY": 490.0, "NVDA": 850.0,
}

_CACHE_TTL = 55  # seconds


class DataFeed:
    def __init__(self) -> None:
        self._cache: dict[str, pd.DataFrame] = {}
        self._cache_ts: dict[str, float] = {}

    # ------------------------------------------------------------------
    # Public interface
    # ------------------------------------------------------------------

    async def get_ohlcv(
        self,
        symbol: str,
        asset_class: str,
        timeframe: str,
        limit: int = 200,
    ) -> Optional[pd.DataFrame]:
        key = f"{symbol}:{timeframe}"
        now = time.monotonic()
        if key in self._cache and now - self._cache_ts.get(key, 0) < _CACHE_TTL:
            return self._cache[key]

        df = await self._fetch(symbol, asset_class, timeframe, limit)

        if df is not None and not df.empty:
            self._cache[key] = df
            self._cache_ts[key] = now

        return df

    async def get_current_price(
        self,
        symbol: str,
        asset_class: str,
    ) -> Optional[float]:
        df = await self.get_ohlcv(symbol, asset_class, settings.strategy.primary_tf, limit=5)
        if df is not None and not df.empty:
            return float(df["close"].iloc[-1])
        return None

    # ------------------------------------------------------------------
    # Routing
    # ------------------------------------------------------------------

    async def _fetch(
        self,
        symbol: str,
        asset_class: str,
        timeframe: str,
        limit: int,
    ) -> Optional[pd.DataFrame]:
        try:
            if asset_class == "crypto":
                return await self._fetch_crypto(symbol, timeframe, limit)
            if asset_class == "forex":
                if settings.broker.oanda_api_key:
                    return await self._fetch_oanda(symbol, timeframe, limit)
                return self._synthetic(symbol, limit, timeframe)
            if asset_class == "equity":
                if settings.broker.alpaca_api_key:
                    return await self._fetch_alpaca(symbol, timeframe, limit)
                return self._synthetic(symbol, limit, timeframe)
        except Exception as exc:
            log.warning("DataFeed error [%s %s]: %s", asset_class, symbol, exc)

        return self._synthetic(symbol, limit, timeframe)

    # ------------------------------------------------------------------
    # Crypto – Binance public OHLCV via CCXT (no credentials needed)
    # ------------------------------------------------------------------

    async def _fetch_crypto(
        self, symbol: str, timeframe: str, limit: int
    ) -> Optional[pd.DataFrame]:
        tf = _TF_CCXT.get(timeframe, "1h")

        def _sync_fetch() -> list:
            import ccxt
            exchange = ccxt.binance()
            if settings.broker.binance_api_key:
                exchange.apiKey = settings.broker.binance_api_key
                exchange.secret = settings.broker.binance_secret
            if settings.broker.binance_testnet:
                exchange.set_sandbox_mode(True)
            return exchange.fetch_ohlcv(symbol, tf, limit=limit)

        loop = asyncio.get_running_loop()
        raw = await loop.run_in_executor(None, _sync_fetch)
        return _ccxt_to_df(raw)

    # ------------------------------------------------------------------
    # Forex – OANDA REST v20 candles
    # ------------------------------------------------------------------

    async def _fetch_oanda(
        self, symbol: str, timeframe: str, limit: int
    ) -> Optional[pd.DataFrame]:
        cfg = settings.broker
        gran = _TF_OANDA.get(timeframe, "H1")
        base = (
            "https://api-fxpractice.oanda.com"
            if cfg.oanda_env == "practice"
            else "https://api-fxtrade.oanda.com"
        )
        url = f"{base}/v3/instruments/{symbol}/candles"
        headers = {"Authorization": f"Bearer {cfg.oanda_api_key}"}
        params = {"count": limit, "granularity": gran, "price": "M"}

        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(url, headers=headers, params=params)
            r.raise_for_status()

        candles = r.json().get("candles", [])
        if not candles:
            return None

        rows = []
        for c in candles:
            if not c.get("complete", True):
                continue
            m = c["mid"]
            rows.append({
                "timestamp": pd.Timestamp(c["time"]),
                "open":  float(m["o"]),
                "high":  float(m["h"]),
                "low":   float(m["l"]),
                "close": float(m["c"]),
                "volume": float(c.get("volume", 0)),
            })

        df = pd.DataFrame(rows).set_index("timestamp")
        df.index = pd.DatetimeIndex(df.index, tz="UTC")
        return df

    # ------------------------------------------------------------------
    # Equities – Alpaca Bars API
    # ------------------------------------------------------------------

    async def _fetch_alpaca(
        self, symbol: str, timeframe: str, limit: int
    ) -> Optional[pd.DataFrame]:
        cfg = settings.broker
        tf = _TF_ALPACA.get(timeframe, "1Hour")
        base = (
            "https://data.sandbox.alpaca.markets"
            if cfg.alpaca_paper
            else "https://data.alpaca.markets"
        )
        url = f"{base}/v2/stocks/{symbol}/bars"
        headers = {
            "APCA-API-KEY-ID": cfg.alpaca_api_key,
            "APCA-API-SECRET-KEY": cfg.alpaca_secret,
        }
        params = {"timeframe": tf, "limit": limit, "adjustment": "raw"}

        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(url, headers=headers, params=params)
            r.raise_for_status()

        bars = r.json().get("bars", [])
        if not bars:
            return None

        df = pd.DataFrame(bars)
        df = df.rename(columns={"t": "timestamp", "o": "open", "h": "high",
                                 "l": "low", "c": "close", "v": "volume"})
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        df = df.set_index("timestamp")[["open", "high", "low", "close", "volume"]]
        return df

    # ------------------------------------------------------------------
    # Synthetic random-walk fallback
    # ------------------------------------------------------------------

    @staticmethod
    def _synthetic(symbol: str, limit: int, timeframe: str) -> pd.DataFrame:
        seed = int(hashlib.md5(symbol.encode()).hexdigest()[:8], 16) % (2 ** 31)
        hour_bucket = int(time.time() // 3600)
        rng = np.random.default_rng(seed ^ hour_bucket)

        base = _BASE_PRICES.get(symbol, 100.0)
        vol = 0.0015  # ~0.15% per candle

        # Random-walk closes
        changes = rng.normal(0, vol, limit)
        closes = base * np.cumprod(1 + changes)

        spreads = np.abs(rng.normal(0, vol / 2, limit)) * closes
        opens = np.concatenate([[closes[0] * (1 + rng.normal(0, vol))], closes[:-1]])
        highs = np.maximum(opens, closes) + spreads * rng.uniform(0.3, 1.0, limit)
        lows  = np.minimum(opens, closes) - spreads * rng.uniform(0.3, 1.0, limit)
        volumes = rng.uniform(500, 5000, limit)

        freq = _TF_CCXT.get(timeframe, "1h")
        index = pd.date_range(end=pd.Timestamp.utcnow(), periods=limit, freq=freq)

        return pd.DataFrame({
            "open":   np.round(opens,   6),
            "high":   np.round(highs,   6),
            "low":    np.round(lows,    6),
            "close":  np.round(closes,  6),
            "volume": np.round(volumes, 2),
        }, index=index)


# ---------------------------------------------------------------------------
# Helper
# ---------------------------------------------------------------------------

def _ccxt_to_df(raw: list) -> Optional[pd.DataFrame]:
    if not raw:
        return None
    df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    df = df.set_index("timestamp")
    return df
