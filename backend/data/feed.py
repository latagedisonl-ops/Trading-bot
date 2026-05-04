"""
Data Feed

Provides OHLCV candles and current price quotes for all asset classes.

Strategy per mode:
  - Crypto (any)   : Binance public REST via CCXT (no API key needed for public endpoints)
  - Forex  (live)  : OANDA REST v20 candles
  - Forex  (dry)   : Synthetic random-walk data with realistic base prices
  - Equity (live)  : Alpaca Bars REST API
  - Equity (dry)   : Synthetic random-walk data

get_ohlcv()     – 55-second cache, used by the 60-second analysis loop
get_price_now() – uncached, direct REST ticker used by the 3-second entry watcher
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

_BASE_PRICES: dict[str, float] = {
    "EUR_USD": 1.0850, "GBP_USD": 1.2720, "USD_JPY": 150.50, "XAU_USD": 2050.0,
    "EUR/USD": 1.0850, "GBP/USD": 1.2720,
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

    # Pairs used for SMT divergence (Strategy A): primary → correlated asset
    _SMT_PAIRS: dict[str, str] = {
        "EUR_USD": "GBP_USD",
        "GBP_USD": "EUR_USD",
        "EUR/USD": "GBP/USD",
        "GBP/USD": "EUR/USD",
        "BTC/USDT": "ETH/USDT",
        "ETH/USDT": "BTC/USDT",
    }

    async def get_correlated_ohlcv(
        self, symbol: str, asset_class: str
    ) -> Optional[pd.DataFrame]:
        """Return OHLCV for the SMT-correlated asset, or None if none defined."""
        corr = self._SMT_PAIRS.get(symbol)
        if corr is None:
            return None
        return await self.get_ohlcv(corr, asset_class, settings.strategy.primary_tf, limit=200)

    async def get_current_price(self, symbol: str, asset_class: str) -> Optional[float]:
        """Cached price via last OHLCV close – used for normal SL/TP monitoring."""
        df = await self.get_ohlcv(symbol, asset_class, settings.strategy.primary_tf, limit=5)
        if df is not None and not df.empty:
            return float(df["close"].iloc[-1])
        return None

    async def get_price_now(self, symbol: str, asset_class: str) -> Optional[float]:
        """
        Fast uncached price fetch for the entry-level watcher (called every 3 s).
        Falls back to last cached close on any failure.
        """
        try:
            if asset_class == "crypto":
                return await self._ticker_binance(symbol)
            if asset_class == "forex" and settings.broker.oanda_api_key:
                return await self._ticker_oanda(symbol)
            if asset_class == "equity" and settings.broker.alpaca_api_key:
                return await self._ticker_alpaca(symbol)
        except Exception as exc:
            log.debug("get_price_now [%s]: %s", symbol, exc)

        df = self._cache.get(f"{symbol}:{settings.strategy.primary_tf}")
        if df is not None and not df.empty:
            return float(df["close"].iloc[-1])
        return None

    # ------------------------------------------------------------------
    # OHLCV routing
    # ------------------------------------------------------------------

    async def _fetch(
        self, symbol: str, asset_class: str, timeframe: str, limit: int
    ) -> Optional[pd.DataFrame]:
        try:
            if asset_class == "crypto":
                return await self._fetch_binance(symbol, timeframe, limit)
            if asset_class == "forex":
                if settings.broker.oanda_api_key:
                    return await self._fetch_oanda(symbol, timeframe, limit)
            if asset_class == "equity":
                if settings.broker.alpaca_api_key:
                    return await self._fetch_alpaca(symbol, timeframe, limit)
        except Exception as exc:
            log.warning("DataFeed [%s %s]: %s", asset_class, symbol, exc)

        return self._synthetic(symbol, limit, timeframe)

    # ------------------------------------------------------------------
    # OHLCV fetchers
    # ------------------------------------------------------------------

    async def _fetch_binance(self, symbol: str, timeframe: str, limit: int) -> Optional[pd.DataFrame]:
        tf = _TF_CCXT.get(timeframe, "1h")

        def _sync() -> list:
            import ccxt
            exchange = ccxt.binance()
            cfg = settings.broker
            if cfg.binance_api_key:
                exchange.apiKey = cfg.binance_api_key
                exchange.secret = cfg.binance_secret
            if cfg.binance_testnet:
                exchange.set_sandbox_mode(True)
            return exchange.fetch_ohlcv(symbol, tf, limit=limit)

        raw = await asyncio.get_running_loop().run_in_executor(None, _sync)
        return _ccxt_to_df(raw)

    async def _fetch_oanda(self, symbol: str, timeframe: str, limit: int) -> Optional[pd.DataFrame]:
        cfg = settings.broker
        base = (
            "https://api-fxpractice.oanda.com"
            if cfg.oanda_env == "practice"
            else "https://api-fxtrade.oanda.com"
        )
        gran = _TF_OANDA.get(timeframe, "H1")
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(
                f"{base}/v3/instruments/{symbol}/candles",
                headers={"Authorization": f"Bearer {cfg.oanda_api_key}"},
                params={"count": limit, "granularity": gran, "price": "M"},
            )
            r.raise_for_status()

        rows = []
        for c in r.json().get("candles", []):
            if not c.get("complete", True):
                continue
            m = c["mid"]
            rows.append({
                "timestamp": pd.Timestamp(c["time"]),
                "open":   float(m["o"]),
                "high":   float(m["h"]),
                "low":    float(m["l"]),
                "close":  float(m["c"]),
                "volume": float(c.get("volume", 0)),
            })
        if not rows:
            return None
        df = pd.DataFrame(rows).set_index("timestamp")
        df.index = pd.DatetimeIndex(df.index, tz="UTC")
        return df

    async def _fetch_alpaca(self, symbol: str, timeframe: str, limit: int) -> Optional[pd.DataFrame]:
        cfg = settings.broker
        # Alpaca market data is always served from data.alpaca.markets regardless
        # of paper vs live mode (only the brokerage/order endpoint differs).
        base = "https://data.alpaca.markets"
        tf = _TF_ALPACA.get(timeframe, "1Hour")
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(
                f"{base}/v2/stocks/{symbol}/bars",
                headers={
                    "APCA-API-KEY-ID": cfg.alpaca_api_key,
                    "APCA-API-SECRET-KEY": cfg.alpaca_secret,
                },
                params={"timeframe": tf, "limit": limit, "adjustment": "raw"},
            )
            r.raise_for_status()

        bars = r.json().get("bars", [])
        if not bars:
            return None
        df = pd.DataFrame(bars).rename(columns={
            "t": "timestamp", "o": "open", "h": "high",
            "l": "low",       "c": "close", "v": "volume",
        })
        df["timestamp"] = pd.to_datetime(df["timestamp"], utc=True)
        return df.set_index("timestamp")[["open", "high", "low", "close", "volume"]]

    # ------------------------------------------------------------------
    # Fast uncached tickers (entry-level watcher)
    # ------------------------------------------------------------------

    async def _ticker_binance(self, symbol: str) -> Optional[float]:
        normalized = symbol.replace("/", "")
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(
                f"https://api.binance.com/api/v3/ticker/price?symbol={normalized}"
            )
            r.raise_for_status()
            return float(r.json()["price"])

    async def _ticker_oanda(self, symbol: str) -> Optional[float]:
        cfg = settings.broker
        base = (
            "https://api-fxpractice.oanda.com"
            if cfg.oanda_env == "practice"
            else "https://api-fxtrade.oanda.com"
        )
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(
                f"{base}/v3/instruments/{symbol}/candles",
                headers={"Authorization": f"Bearer {cfg.oanda_api_key}"},
                params={"count": 1, "granularity": "S5", "price": "M"},
            )
            r.raise_for_status()
        candles = r.json().get("candles", [])
        return float(candles[-1]["mid"]["c"]) if candles else None

    async def _ticker_alpaca(self, symbol: str) -> Optional[float]:
        cfg = settings.broker
        base = "https://data.alpaca.markets"
        async with httpx.AsyncClient(timeout=3) as client:
            r = await client.get(
                f"{base}/v2/stocks/{symbol}/quotes/latest",
                headers={
                    "APCA-API-KEY-ID": cfg.alpaca_api_key,
                    "APCA-API-SECRET-KEY": cfg.alpaca_secret,
                },
            )
            r.raise_for_status()
        q = r.json().get("quote", {})
        ask, bid = q.get("ap"), q.get("bp")
        return (ask + bid) / 2 if ask and bid else None

    # ------------------------------------------------------------------
    # Synthetic random-walk fallback
    # ------------------------------------------------------------------

    @staticmethod
    def _synthetic(symbol: str, limit: int, timeframe: str) -> pd.DataFrame:
        seed = int(hashlib.md5(symbol.encode()).hexdigest()[:8], 16) % (2 ** 31)
        rng = np.random.default_rng(seed ^ int(time.time() // 3600))

        base = _BASE_PRICES.get(symbol, 100.0)
        vol = 0.0015

        closes = base * np.cumprod(1 + rng.normal(0, vol, limit))
        spreads = np.abs(rng.normal(0, vol / 2, limit)) * closes
        opens = np.concatenate([[closes[0] * (1 + rng.normal(0, vol))], closes[:-1]])
        highs = np.maximum(opens, closes) + spreads * rng.uniform(0.3, 1.0, limit)
        lows  = np.minimum(opens, closes) - spreads * rng.uniform(0.3, 1.0, limit)

        _TF_PANDAS = {
            "M1": "1min", "M5": "5min", "M15": "15min", "M30": "30min",
            "H1": "1h",   "H4": "4h",   "D1": "1D",     "W1": "1W",
        }
        freq = _TF_PANDAS.get(timeframe, "1h")
        index = pd.date_range(end=pd.Timestamp.utcnow(), periods=limit, freq=freq)

        return pd.DataFrame({
            "open":   np.round(opens,   6),
            "high":   np.round(highs,   6),
            "low":    np.round(lows,    6),
            "close":  np.round(closes,  6),
            "volume": np.round(rng.uniform(500, 5000, limit), 2),
        }, index=index)


def _ccxt_to_df(raw: list) -> Optional[pd.DataFrame]:
    if not raw:
        return None
    df = pd.DataFrame(raw, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["timestamp"] = pd.to_datetime(df["timestamp"], unit="ms", utc=True)
    return df.set_index("timestamp")
