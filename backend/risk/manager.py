"""
Risk Manager

Responsibilities:
  - Calculate position size from % risk per trade
  - Set SL/TP from market structure (ATR-based) or fixed R:R
  - Enforce max drawdown rules
  - Calculate R:R ratio for a given trade setup
"""

from __future__ import annotations

import logging
from typing import Optional, Tuple

import numpy as np

from backend.core.config import settings

log = logging.getLogger(__name__)

# Pip / point values per asset class
_PIP_VALUE = {
    "forex":  0.0001,   # standard; overridden for JPY pairs
    "crypto": 1.0,      # USDT-quoted: $1 per unit per dollar
    "equity": 1.0,      # 1 share = 1 unit
}


class RiskManager:
    def __init__(self):
        self._cfg = settings.risk

    # ------------------------------------------------------------------
    # Position sizing  (fixed fractional)
    # ------------------------------------------------------------------

    def calculate_position(
        self,
        balance: float,
        entry: float,
        stop_loss: float,
        symbol: str,
        asset_class: str,
        atr: Optional[float] = None,
    ) -> Tuple[float, float]:
        """
        Returns (position_size, risk_amount_in_account_currency).

        Formula:
          risk_amount = balance * risk_pct / 100
          distance_in_price = |entry - stop_loss|
          position_size = risk_amount / distance_in_price
        """
        risk_amount = balance * self._cfg.risk_per_trade_pct / 100.0
        distance = abs(entry - stop_loss)

        if distance == 0:
            log.warning("SL distance is zero for %s – cannot size position", symbol)
            return 0.0, 0.0

        raw_size = risk_amount / distance

        # Apply asset-class minimum / rounding
        if asset_class == "forex":
            # Round to nearest 1000 units (micro lot = 1000, mini = 10000, standard = 100000)
            position_size = max(1000, round(raw_size / 1000) * 1000)
        elif asset_class == "crypto":
            # Round to 3 decimal places
            position_size = max(0.001, round(raw_size, 3))
        else:
            # Equities: whole shares
            position_size = max(1, int(raw_size))

        log.debug(
            "Position sizing: balance=%.2f risk_pct=%.2f%% risk_$=%.2f "
            "distance=%.5f size=%s asset=%s",
            balance, self._cfg.risk_per_trade_pct, risk_amount,
            distance, position_size, asset_class,
        )
        return float(position_size), round(risk_amount, 4)

    # ------------------------------------------------------------------
    # Stop-loss / Take-profit placement
    # ------------------------------------------------------------------

    def calc_sl_tp_structure(
        self,
        entry: float,
        direction: str,
        atr: float,
        structure_level: Optional[float] = None,
        rr: Optional[float] = None,
    ) -> Tuple[float, float]:
        """
        SL: just beyond the structure level (OB / FVG edge) with 1 ATR buffer.
        TP: entry ± (distance_to_SL * R:R).
        Falls back to pure ATR-based SL if no structure level provided.
        """
        rr_ratio = rr or self._cfg.default_rr_ratio

        if structure_level is not None:
            sl_distance = abs(entry - structure_level) + atr
        else:
            sl_distance = atr * 1.5

        if direction == "long":
            sl = entry - sl_distance
            tp = entry + sl_distance * rr_ratio
        else:
            sl = entry + sl_distance
            tp = entry - sl_distance * rr_ratio

        return round(sl, 6), round(tp, 6)

    def calc_sl_tp_fixed_rr(
        self,
        entry: float,
        direction: str,
        atr: float,
        rr: Optional[float] = None,
    ) -> Tuple[float, float]:
        """Fixed 1.5× ATR stop, R:R take-profit."""
        rr_ratio = rr or self._cfg.default_rr_ratio
        sl_dist = atr * 1.5
        if direction == "long":
            return round(entry - sl_dist, 6), round(entry + sl_dist * rr_ratio, 6)
        return round(entry + sl_dist, 6), round(entry - sl_dist * rr_ratio, 6)

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def calc_rr(entry: float, sl: float, tp: float) -> float:
        sl_dist = abs(entry - sl)
        tp_dist = abs(tp - entry)
        if sl_dist == 0:
            return 0.0
        return round(tp_dist / sl_dist, 2)

    def passes_risk_filter(self, rr: float, risk_pct: float) -> bool:
        return rr >= self._cfg.default_rr_ratio * 0.8 and risk_pct <= self._cfg.risk_per_trade_pct * 2
