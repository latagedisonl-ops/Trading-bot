"""
Signal Engine – aggregates SMC + ICT + Indicator analyses into a single
tradeable signal.

Scoring model:
  - SMC score  (0-1)  × 40%
  - ICT score  (0-1)  × 35%
  - Indicator  (0-1)  × 25%
  = composite confidence  (0-1)

A signal is "confirmed" when composite >= 0.55 AND the direction agrees
across at least 2 of the 3 modules.
"""

from __future__ import annotations

import logging
from typing import Optional

import pandas as pd

from backend.models.trade import AssetClass, Signal, SignalType, TradeDirection
from backend.risk.manager import RiskManager
from backend.strategies.ict import analyse_ict
from backend.strategies.indicators import analyse_indicators
from backend.strategies.smc import analyse_smc
from backend.core.config import settings

log = logging.getLogger(__name__)

_WEIGHTS = {"smc": 0.40, "ict": 0.35, "indicator": 0.25}
_CONFIRM_THRESHOLD = 0.55
_POTENTIAL_THRESHOLD = 0.35


class SignalEngine:
    def __init__(self):
        self._risk = RiskManager()

    async def analyse(
        self,
        ohlcv: pd.DataFrame,
        symbol: str,
        asset_class: str,
    ) -> Optional[Signal]:
        """
        Run all three analysis layers and generate a Signal if
        confidence exceeds the potential threshold.
        Returns None if market conditions are unfavourable.
        """
        try:
            smc = analyse_smc(ohlcv)
            ict = analyse_ict(ohlcv)
            ind = analyse_indicators(ohlcv)
        except Exception as exc:
            log.exception("Analysis error for %s: %s", symbol, exc)
            return None

        # --- Direction consensus ---
        direction_votes = {
            "smc": smc.bias,
            "ict": "bullish" if (ict.ote_zone and ict.ote_zone.direction == "long") else "bearish",
            "indicator": "bullish" if ind.trend == "uptrend" else "bearish",
        }
        bullish_votes = sum(1 for v in direction_votes.values() if v == "bullish")
        bearish_votes = sum(1 for v in direction_votes.values() if v == "bearish")

        if bullish_votes >= 2:
            direction = TradeDirection.LONG
        elif bearish_votes >= 2:
            direction = TradeDirection.SHORT
        else:
            return None    # no consensus

        # --- Composite score ---
        composite = (
            smc.score * _WEIGHTS["smc"] +
            ict.score * _WEIGHTS["ict"] +
            ind.score * _WEIGHTS["indicator"]
        )
        composite = round(composite, 3)

        if composite < _POTENTIAL_THRESHOLD:
            return None

        # --- Derive entry, SL, TP ---
        current_price = float(ohlcv["close"].iloc[-1])

        # Ideal entry = nearest unmitigated OB/FVG level so the entry watcher
        # can trigger the moment price retraces to that structure zone.
        # Falls back to current price when no structure is available.
        ideal_entry: float
        structure_level: Optional[float] = None

        if direction == TradeDirection.LONG:
            if smc.nearest_ob:
                # For a long: wait for retrace to the OB top (demand zone upper edge)
                ideal_entry = smc.nearest_ob.top
                structure_level = smc.nearest_ob.bottom   # SL below OB
            elif smc.nearest_fvg:
                ideal_entry = (smc.nearest_fvg.top + smc.nearest_fvg.bottom) / 2
                structure_level = smc.nearest_fvg.bottom
            elif ict.ote_zone and ict.ote_zone.in_zone:
                ideal_entry = (ict.ote_zone.ote_high + ict.ote_zone.ote_low) / 2
                structure_level = ict.ote_zone.ote_low
            else:
                ideal_entry = current_price
        else:  # SHORT
            if smc.nearest_ob:
                # For a short: wait for retrace to the OB bottom (supply zone lower edge)
                ideal_entry = smc.nearest_ob.bottom
                structure_level = smc.nearest_ob.top      # SL above OB
            elif smc.nearest_fvg:
                ideal_entry = (smc.nearest_fvg.top + smc.nearest_fvg.bottom) / 2
                structure_level = smc.nearest_fvg.top
            elif ict.ote_zone and ict.ote_zone.in_zone:
                ideal_entry = (ict.ote_zone.ote_high + ict.ote_zone.ote_low) / 2
                structure_level = ict.ote_zone.ote_high
            else:
                ideal_entry = current_price

        if settings.risk.use_structure_sl:
            sl, tp = self._risk.calc_sl_tp_structure(
                entry=ideal_entry,
                direction=direction,
                atr=ind.atr,
                structure_level=structure_level,
            )
        else:
            sl, tp = self._risk.calc_sl_tp_fixed_rr(
                entry=ideal_entry,
                direction=direction,
                atr=ind.atr,
            )

        rr = self._risk.calc_rr(ideal_entry, sl, tp)
        if rr < settings.risk.default_rr_ratio * 0.75:
            return None     # not worth it

        signal_type = (
            SignalType.CONFIRMED if composite >= _CONFIRM_THRESHOLD else SignalType.POTENTIAL
        )

        notes = (
            f"market_price={round(current_price, 6)} | "
            f"SMC: bias={smc.bias} bos={smc.bos} ob={bool(smc.nearest_ob)} fvg={bool(smc.nearest_fvg)} | "
            f"ICT: kz={ict.killzone.name}({ict.killzone.is_active}) sweep={len(ict.liquidity_sweeps)} ote={ict.ote_zone.in_zone if ict.ote_zone else False} | "
            f"IND: rsi={ind.rsi.value}({ind.rsi.signal}) macd={ind.macd.crossover} trend={ind.trend}"
        )

        return Signal(
            symbol=symbol,
            asset_class=asset_class,
            direction=direction,
            signal_type=signal_type,
            entry_price=round(ideal_entry, 6),
            suggested_sl=sl,
            suggested_tp=tp,
            strategy=self._strategy_label(smc, ict),
            timeframe=settings.strategy.primary_tf,
            confidence=composite,
            smc_score=smc.score,
            ict_score=ict.score,
            indicator_score=ind.score,
            notes=notes,
        )

    @staticmethod
    def _strategy_label(smc, ict) -> str:
        parts = []
        if smc.nearest_ob:
            parts.append("OB")
        if smc.nearest_fvg:
            parts.append("FVG")
        if smc.bos:
            parts.append("BOS")
        if ict.ote_zone and ict.ote_zone.in_zone:
            parts.append("OTE")
        if any(s.reversed for s in ict.liquidity_sweeps[-3:]):
            parts.append("SWEEP")
        return "SMC_ICT_" + "+".join(parts) if parts else "SMC_ICT"
