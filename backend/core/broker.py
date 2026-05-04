"""
Broker abstraction layer.

Each broker class exposes a common interface:
  - get_balance() -> float
  - place_order(symbol, direction, size, sl, tp) -> dict
  - close_order(order_id) -> dict
  - modify_stop_loss(order_id, symbol, new_sl) -> dict
  - get_open_positions() -> list[dict]

Supported brokers:
  - OandaBroker  (Forex via REST v20)
  - BinanceBroker (Crypto via CCXT – all calls run in executor to avoid blocking)
  - AlpacaBroker  (Equities via Alpaca REST)
  - DryRunBroker  (in-memory simulation for testing)
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Dict, List, Optional

import httpx

from backend.core.config import settings

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Abstract base
# ---------------------------------------------------------------------------

class BaseBroker(ABC):
    name: str = "base"

    @abstractmethod
    async def get_balance(self) -> float: ...

    @abstractmethod
    async def place_order(
        self,
        symbol: str,
        direction: str,        # "long" | "short"
        size: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
    ) -> Dict[str, Any]: ...

    @abstractmethod
    async def close_order(self, order_id: str, symbol: str) -> Dict[str, Any]: ...

    @abstractmethod
    async def modify_stop_loss(
        self, order_id: str, symbol: str, new_sl: float
    ) -> Dict[str, Any]: ...

    @abstractmethod
    async def get_open_positions(self) -> List[Dict[str, Any]]: ...


# ---------------------------------------------------------------------------
# Dry-run broker (no real money)
# ---------------------------------------------------------------------------

class DryRunBroker(BaseBroker):
    name = "dry_run"

    def __init__(self, starting_balance: float = 10_000.0):
        self._balance = starting_balance
        self._positions: Dict[str, Dict] = {}

    async def get_balance(self) -> float:
        return self._balance

    async def place_order(
        self,
        symbol: str,
        direction: str,
        size: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
    ) -> Dict[str, Any]:
        order_id = str(uuid.uuid4())[:8]
        order = {
            "order_id": order_id,
            "symbol": symbol,
            "direction": direction,
            "size": size,
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "opened_at": datetime.utcnow().isoformat(),
            "status": "open",
        }
        self._positions[order_id] = order
        log.info("[DRY RUN] Placed %s %s @ %.5f  SL=%.5f TP=%.5f", direction, symbol, entry_price, stop_loss, take_profit)
        return order

    async def close_order(self, order_id: str, symbol: str) -> Dict[str, Any]:
        pos = self._positions.pop(order_id, None)
        if pos:
            log.info("[DRY RUN] Closed order %s for %s", order_id, symbol)
            pos["status"] = "closed"
        return pos or {}

    async def modify_stop_loss(self, order_id: str, symbol: str, new_sl: float) -> Dict[str, Any]:
        pos = self._positions.get(order_id)
        if pos:
            old_sl = pos.get("stop_loss")
            pos["stop_loss"] = new_sl
            log.info("[DRY RUN] SL updated %s: %.5f → %.5f", symbol, old_sl, new_sl)
        return pos or {}

    async def get_open_positions(self) -> List[Dict[str, Any]]:
        return list(self._positions.values())


# ---------------------------------------------------------------------------
# OANDA broker (Forex)
# ---------------------------------------------------------------------------

class OandaBroker(BaseBroker):
    name = "oanda"

    _BASE_LIVE     = "https://api-fxtrade.oanda.com/v3"
    _BASE_PRACTICE = "https://api-fxpractice.oanda.com/v3"

    def __init__(self):
        cfg = settings.broker
        self._account_id = cfg.oanda_account_id
        self._base = self._BASE_PRACTICE if cfg.oanda_env == "practice" else self._BASE_LIVE
        self._headers = {
            "Authorization": f"Bearer {cfg.oanda_api_key}",
            "Content-Type": "application/json",
        }

    async def get_balance(self) -> float:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(
                f"{self._base}/accounts/{self._account_id}/summary",
                headers=self._headers,
            )
            r.raise_for_status()
            return float(r.json()["account"]["balance"])

    async def place_order(
        self,
        symbol: str,
        direction: str,
        size: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
    ) -> Dict[str, Any]:
        units = size if direction == "long" else -size
        body = {
            "order": {
                "type": "MARKET",
                "instrument": symbol,
                "units": str(int(units)),
                "stopLossOnFill":   {"price": f"{stop_loss:.5f}"},
                "takeProfitOnFill": {"price": f"{take_profit:.5f}"},
                "timeInForce": "FOK",
                "positionFill": "DEFAULT",
            }
        }
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.post(
                f"{self._base}/accounts/{self._account_id}/orders",
                headers=self._headers,
                json=body,
            )
            r.raise_for_status()
            data = r.json()
            order_id = data.get("orderFillTransaction", {}).get("id", "unknown")
            log.info("[OANDA] Order placed %s %s units=%s id=%s", direction, symbol, units, order_id)
            return {"order_id": order_id, "raw": data}

    async def close_order(self, order_id: str, symbol: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.put(
                f"{self._base}/accounts/{self._account_id}/positions/{symbol}/close",
                headers=self._headers,
                json={"longUnits": "ALL", "shortUnits": "ALL"},
            )
            r.raise_for_status()
            return r.json()

    async def modify_stop_loss(self, order_id: str, symbol: str, new_sl: float) -> Dict[str, Any]:
        body = {"stopLoss": {"price": f"{new_sl:.5f}", "timeInForce": "GTC"}}
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.put(
                f"{self._base}/accounts/{self._account_id}/trades/{order_id}/orders",
                headers=self._headers,
                json=body,
            )
            r.raise_for_status()
            log.info("[OANDA] SL updated trade %s to %.5f", order_id, new_sl)
            return r.json()

    async def get_open_positions(self) -> List[Dict[str, Any]]:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(
                f"{self._base}/accounts/{self._account_id}/openPositions",
                headers=self._headers,
            )
            r.raise_for_status()
            return r.json().get("positions", [])


# ---------------------------------------------------------------------------
# Binance broker (Crypto via CCXT) – all sync calls run in executor
# ---------------------------------------------------------------------------

class BinanceBroker(BaseBroker):
    name = "binance"

    def __init__(self):
        try:
            import ccxt
        except ImportError:
            raise RuntimeError("Install ccxt: pip install ccxt")

        cfg = settings.broker
        self._exchange = ccxt.binance({
            "apiKey": cfg.binance_api_key,
            "secret": cfg.binance_secret,
            "enableRateLimit": True,
            "options": {
                "defaultType": "future",
                # Auto-correct local clock drift against Binance server time.
                # This prevents -1021 (timestamp out of range) which can cascade
                # into -2015 (auth rejected) when drift exceeds recvWindow.
                "adjustForTimeDifference": True,
                "recvWindow": 10000,
            },
        })
        mode = "TESTNET" if cfg.binance_testnet else "LIVE"
        if cfg.binance_testnet:
            self._exchange.set_sandbox_mode(True)
        log.info("[BINANCE] Broker initialised — mode=%s key_prefix=%s", mode, cfg.binance_api_key[:8] if cfg.binance_api_key else "MISSING")

    async def _run(self, fn):
        """Execute a synchronous CCXT call in the default thread executor."""
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(None, fn)
        except Exception as exc:
            log.error("[BINANCE] API call failed: %s", exc)
            raise

    async def get_balance(self) -> float:
        balance = await self._run(self._exchange.fetch_balance)
        return float(balance.get("USDT", {}).get("free", 0))

    async def place_order(
        self,
        symbol: str,
        direction: str,
        size: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
    ) -> Dict[str, Any]:
        side = "buy" if direction == "long" else "sell"
        sl_side = "sell" if direction == "long" else "buy"

        order = await self._run(
            lambda: self._exchange.create_order(symbol, "market", side, size)
        )
        await self._run(
            lambda: self._exchange.create_order(
                symbol, "stop_market", sl_side, size, None, {"stopPrice": stop_loss}
            )
        )
        await self._run(
            lambda: self._exchange.create_order(
                symbol, "take_profit_market", sl_side, size, None, {"stopPrice": take_profit}
            )
        )
        log.info("[BINANCE] Order placed %s %s size=%s", direction, symbol, size)
        return {"order_id": order["id"], "raw": order}

    async def close_order(self, order_id: str, symbol: str) -> Dict[str, Any]:
        return await self._run(lambda: self._exchange.cancel_order(order_id, symbol))

    async def modify_stop_loss(self, order_id: str, symbol: str, new_sl: float) -> Dict[str, Any]:
        # Cancel old SL order, create a new one at the breakeven price
        try:
            await self._run(lambda: self._exchange.cancel_order(order_id, symbol))
        except Exception as exc:
            log.warning("[BINANCE] Could not cancel old SL order %s: %s", order_id, exc)
        new_order = await self._run(
            lambda: self._exchange.create_order(
                symbol, "stop_market", "sell", 0, None, {"stopPrice": new_sl, "closePosition": True}
            )
        )
        log.info("[BINANCE] New SL order placed @ %.5f for %s", new_sl, symbol)
        return {"order_id": new_order.get("id"), "raw": new_order}

    async def get_open_positions(self) -> List[Dict[str, Any]]:
        return await self._run(self._exchange.fetch_positions)


# ---------------------------------------------------------------------------
# Alpaca broker (US Equities)
# ---------------------------------------------------------------------------

class AlpacaBroker(BaseBroker):
    name = "alpaca"

    _BASE_PAPER = "https://paper-api.alpaca.markets"
    _BASE_LIVE  = "https://api.alpaca.markets"

    def __init__(self):
        cfg = settings.broker
        self._base = self._BASE_PAPER if cfg.alpaca_paper else self._BASE_LIVE
        self._headers = {
            "APCA-API-KEY-ID":     cfg.alpaca_api_key,
            "APCA-API-SECRET-KEY": cfg.alpaca_secret,
        }

    async def get_balance(self) -> float:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{self._base}/v2/account", headers=self._headers)
            r.raise_for_status()
            # Use cash (not portfolio_value) so position sizing isn't inflated by unrealised P&L
            return float(r.json()["cash"])

    async def _is_market_open(self, client: httpx.AsyncClient) -> bool:
        r = await client.get(f"{self._base}/v2/clock", headers=self._headers)
        r.raise_for_status()
        return bool(r.json().get("is_open", False))

    async def place_order(
        self,
        symbol: str,
        direction: str,
        size: float,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
    ) -> Dict[str, Any]:
        side = "buy" if direction == "long" else "sell"
        qty = int(round(size))
        if qty < 1:
            raise ValueError(
                f"Equity order quantity too small: {size:.4f} shares rounds to {qty} "
                "(minimum 1 for bracket orders)"
            )

        body = {
            "symbol": symbol,
            "qty": str(qty),
            "side": side,
            "type": "market",
            "time_in_force": "day",
            "order_class": "bracket",
            "stop_loss":   {"stop_price":  str(round(stop_loss, 2))},
            "take_profit": {"limit_price": str(round(take_profit, 2))},
        }
        async with httpx.AsyncClient(timeout=10) as client:
            if not await self._is_market_open(client):
                raise RuntimeError(
                    f"US equity market is closed – bracket order for {symbol} skipped. "
                    "Signal will be retried when market reopens."
                )
            r = await client.post(f"{self._base}/v2/orders", headers=self._headers, json=body)
            if r.status_code >= 400:
                log.error("[ALPACA] Order rejected (%s) for %s: %s", r.status_code, symbol, r.text)
            r.raise_for_status()
            data = r.json()
            log.info("[ALPACA] Order placed %s %s qty=%s id=%s", side, symbol, qty, data["id"])
            return {"order_id": data["id"], "raw": data}

    async def close_order(self, order_id: str, symbol: str) -> Dict[str, Any]:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.delete(f"{self._base}/v2/orders/{order_id}", headers=self._headers)
            r.raise_for_status()
            return {"closed": True}

    async def modify_stop_loss(self, order_id: str, symbol: str, new_sl: float) -> Dict[str, Any]:
        body = {"stop_price": str(round(new_sl, 5))}
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.patch(
                f"{self._base}/v2/orders/{order_id}", headers=self._headers, json=body
            )
            r.raise_for_status()
            log.info("[ALPACA] SL updated order %s to %.5f", order_id, new_sl)
            return r.json()

    async def get_open_positions(self) -> List[Dict[str, Any]]:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{self._base}/v2/positions", headers=self._headers)
            r.raise_for_status()
            return r.json()


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_broker(asset_class: str) -> BaseBroker:
    if settings.dry_run:
        return DryRunBroker()
    if asset_class == "forex":
        return OandaBroker()
    if asset_class == "crypto":
        return BinanceBroker()
    if asset_class == "equity":
        return AlpacaBroker()
    raise ValueError(f"Unknown asset class: {asset_class}")
