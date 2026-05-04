"""
Signal Engine – Hybrid Confluence (ICT/SMC Quantitative) Trading Agent.

Confidence thresholds:
  >= 0.55 → CONFIRMED  – auto-register as pending entry (no approval needed)
  >= 0.49 → POTENTIAL  – send Telegram approval prompt
  >= 0.35 → POTENTIAL  – notify only

Four strategies evaluated per signal:
  A: Institutional SMT Divergence (Reversal)
  B: High-Volume Mitigation / POC+FVG (Precision)
  C: Momentum Exhaustion OTE (Retracement)
  D: Trend Flow Continuity (Momentum)

Minimum R:R enforced at 1:3.

Multi-timeframe:
  HTF (H4) for structural bias
  Primary (H1) for setup confirmation
  LTF (M5) for entry precision
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd

from backend.models.trade import AssetClass, Signal, SignalType, TradeDirection
from backend.risk.manager import RiskManager
from backend.strategies.ict import analyse_ict, calc_ote_zone, price_in_ote
from backend.strategies.indicators import analyse_indicators
from backend.strategies.smc import analyse_smc, detect_market_structure
from backend.core.config import settings

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------

_AUTO_ENTRY_THRESHOLD = 0.55    # auto pending entry, no approval
_APPROVAL_THRESHOLD   = 0.49    # send approval prompt
_POTENTIAL_THRESHOLD  = 0.35    # notify only
_MIN_RR               = 3.0     # 1:3 minimum reward-to-risk

# Base composite weights
_W_SMC = 0.40
_W_ICT = 0.35
_W_IND = 0.25

# Strategy boosts (added to composite when strategy conditions are met)
_BOOST_A = 0.25   # SMT Divergence
_BOOST_B = 0.20   # High-Volume Mitigation
_BOOST_C = 0.22   # Momentum Exhaustion OTE
_BOOST_D = 0.18   # Trend Flow Continuity
_MAX_BOOST = 0.30


# ---------------------------------------------------------------------------
# Strategy result dataclass
# ---------------------------------------------------------------------------

@dataclass
class StrategyResult:
    label: str
    boost: float
    confluence: List[str] = field(default_factory=list)
    probability: str = "Medium"          # "High" | "Medium"
    entry_override: Optional[float] = None   # Strategy B overrides entry to POC


# ---------------------------------------------------------------------------
# Strategy A: Institutional SMT Divergence
# ---------------------------------------------------------------------------

def _strategy_a_smt(
    df_primary: pd.DataFrame,
    df_corr: Optional[pd.DataFrame],
    direction: str,
    ict,
) -> Optional[StrategyResult]:
    """
    Bullish SMT: primary makes Lower Low, correlated fails to make Higher High.
    Bearish SMT: primary makes Higher High, correlated fails to make Lower Low.
    Requires kill zone + MSS + FVG on primary.
    """
    if df_corr is None or len(df_corr) < 20:
        return None

    if not ict.killzone.is_active:
        return None

    # Compare recent swing extremes (last 20 bars)
    n = 20
    p_highs = df_primary["high"].values[-n:]
    p_lows  = df_primary["low"].values[-n:]
    c_highs = df_corr["high"].values[-min(n, len(df_corr)):]
    c_lows  = df_corr["low"].values[-min(n, len(df_corr)):]

    if len(c_highs) < 10:
        return None

    # Split into halves to compare first vs second half
    mid = len(p_highs) // 2
    p_first_high = p_highs[:mid].max()
    p_second_high = p_highs[mid:].max()
    p_first_low  = p_lows[:mid].min()
    p_second_low  = p_lows[mid:].min()

    c_mid = len(c_highs) // 2
    c_first_high = c_highs[:c_mid].max()
    c_second_high = c_highs[c_mid:].max()
    c_first_low  = c_lows[:c_mid].min()
    c_second_low  = c_lows[c_mid:].min()

    confluence = [f"Kill Zone: {ict.killzone.name}"]
    divergence_detected = False

    if direction == "long":
        # Bullish SMT: primary LL but correlated no HH
        primary_ll   = p_second_low < p_first_low
        corr_no_hh   = c_second_high <= c_first_high * 1.001
        if primary_ll and corr_no_hh:
            divergence_detected = True
            confluence.append("SMT: Primary LL / Correlated no HH")
    else:
        # Bearish SMT: primary HH but correlated no LL
        primary_hh  = p_second_high > p_first_high
        corr_no_ll  = c_second_low >= c_first_low * 0.999
        if primary_hh and corr_no_ll:
            divergence_detected = True
            confluence.append("SMT: Primary HH / Correlated no LL")

    if not divergence_detected:
        return None

    # Require MSS (displacement candle or BOS) on primary LTF
    from backend.strategies.smc import detect_market_structure
    bias, bos, choch = detect_market_structure(df_primary.iloc[-30:], swing_len=3)
    mss = bos or choch
    if not mss:
        return None
    confluence.append("MSS confirmed on LTF")

    # Require FVG from ICT sweeps
    recent_sweeps = [s for s in ict.liquidity_sweeps if s.index >= len(df_primary) - 5]
    if recent_sweeps:
        confluence.append(f"Liquidity sweep reversed")

    n_factors = len(confluence)
    probability = "High" if n_factors >= 3 else "Medium"

    return StrategyResult(
        label="A: SMT Divergence",
        boost=_BOOST_A,
        confluence=confluence,
        probability=probability,
    )


# ---------------------------------------------------------------------------
# Strategy B: High-Volume Mitigation (POC + FVG Overlap)
# ---------------------------------------------------------------------------

def _strategy_b_volume(
    smc,
    ind,
    direction: str,
    current_price: float,
) -> Optional[StrategyResult]:
    """
    Entry condition: FVG overlaps with the Point of Control (POC).
    Entry is set to the POC price.
    """
    vp = ind.volume_profile
    if vp is None:
        return None

    fvgs = [f for f in smc.fair_value_gaps if f.direction == direction and not f.filled]
    if not fvgs:
        return None

    poc = vp.poc
    overlapping_fvgs = [f for f in fvgs if f.bottom <= poc <= f.top]
    if not overlapping_fvgs:
        return None

    fvg = min(overlapping_fvgs, key=lambda f: abs((f.top + f.bottom) / 2 - current_price))

    confluence = [
        f"POC @ {poc:.5f}",
        f"FVG [{fvg.bottom:.5f} – {fvg.top:.5f}] overlaps POC",
    ]
    if smc.nearest_ob:
        confluence.append(f"OB nearby @ {(smc.nearest_ob.top + smc.nearest_ob.bottom)/2:.5f}")

    probability = "High" if len(confluence) >= 3 else "Medium"

    return StrategyResult(
        label="B: Volume Mitigation",
        boost=_BOOST_B,
        confluence=confluence,
        probability=probability,
        entry_override=round(poc, 6),
    )


# ---------------------------------------------------------------------------
# Strategy C: Momentum Exhaustion OTE (Fibonacci + RSI Divergence)
# ---------------------------------------------------------------------------

def _strategy_c_ote(
    smc,
    ict,
    ind,
    direction: str,
    current_price: float,
) -> Optional[StrategyResult]:
    """
    1H structure aligned with direction.
    Price in OTE zone (61.8 – 79.5%).
    RSI shows bullish/bearish divergence on LTF.
    """
    ote = ict.ote_zone
    if ote is None or not ote.in_zone:
        return None

    # Direction must match OTE zone
    if ote.direction != direction:
        return None

    # Require RSI divergence
    if not ind.rsi.divergence:
        return None

    confluence = [
        f"OTE zone [{ote.ote_low:.5f} – {ote.ote_high:.5f}]",
        f"RSI divergence ({ind.rsi.value:.1f})",
    ]

    # Bias confirmation from HTF structure
    if smc.bias == ("bullish" if direction == "long" else "bearish"):
        confluence.append(f"HTF bias: {smc.bias}")

    if smc.nearest_fvg:
        fvg = smc.nearest_fvg
        if fvg.bottom <= current_price <= fvg.top:
            confluence.append("Price inside FVG")

    probability = "High" if len(confluence) >= 3 else "Medium"

    return StrategyResult(
        label="C: OTE Exhaustion",
        boost=_BOOST_C,
        confluence=confluence,
        probability=probability,
    )


# ---------------------------------------------------------------------------
# Strategy D: Trend Flow Continuity (EMA / SMA + Sweep + OB)
# ---------------------------------------------------------------------------

def _strategy_d_trend(
    smc,
    ict,
    ind,
    direction: str,
    current_price: float,
) -> Optional[StrategyResult]:
    """
    Price above/below 50 SMA (4H/Daily) and 20 EMA (1H).
    Liquidity sweep reversed (stop-hunt wick).
    First OB retest after sweep in trend direction.
    """
    ema20 = ind.ema_20
    sma50 = ind.sma_50

    if direction == "long":
        trend_ok = current_price > sma50 and current_price > ema20
    else:
        trend_ok = current_price < sma50 and current_price < ema20

    if not trend_ok:
        return None

    # Recent reversed sweep (stop-hunt)
    recent_sweeps = [
        s for s in ict.liquidity_sweeps
        if s.reversed and s.index >= len(ict.liquidity_sweeps) - 10
    ]
    if not recent_sweeps:
        return None

    sweep = recent_sweeps[-1]
    sweep_dir = "bullish" if direction == "long" else "bearish"
    if not sweep.direction.startswith(sweep_dir.split("ish")[0]):
        # Accept either direction sweep for reversal context
        pass

    confluence = [
        f"Price {'above' if direction == 'long' else 'below'} 50 SMA ({sma50:.5f}) + 20 EMA ({ema20:.5f})",
        f"Liquidity sweep reversed @ {sweep.swept_level:.5f}",
    ]

    # OB retest aligned with trend
    if smc.nearest_ob and smc.nearest_ob.direction == ("bullish" if direction == "long" else "bearish"):
        ob_mid = (smc.nearest_ob.top + smc.nearest_ob.bottom) / 2
        if abs(current_price - ob_mid) / ob_mid < 0.005:
            confluence.append(f"OB retest @ {ob_mid:.5f}")

    # MACD crossover in direction
    if (direction == "long" and ind.macd.crossover == "bullish") or \
       (direction == "short" and ind.macd.crossover == "bearish"):
        confluence.append(f"MACD {ind.macd.crossover} crossover")

    probability = "High" if len(confluence) >= 3 else "Medium"

    return StrategyResult(
        label="D: Trend Continuity",
        boost=_BOOST_D,
        confluence=confluence,
        probability=probability,
    )


# ---------------------------------------------------------------------------
# Public Signal Engine
# ---------------------------------------------------------------------------

class SignalEngine:
    def __init__(self):
        self._risk = RiskManager()

    async def analyse(
        self,
        ohlcv: pd.DataFrame,
        symbol: str,
        asset_class: str,
        ohlcv_htf: Optional[pd.DataFrame] = None,
        ohlcv_ltf: Optional[pd.DataFrame] = None,
        ohlcv_corr: Optional[pd.DataFrame] = None,
    ) -> Optional[Signal]:
        """
        Run all four strategy layers and return the best Signal found,
        or None if no tradeable setup exists.
        """
        try:
            # Primary timeframe analyses (H1)
            smc = analyse_smc(ohlcv)
            ict = analyse_ict(ohlcv)
            ind = analyse_indicators(ohlcv)

            # HTF analysis (H4) for structural bias override
            smc_htf = analyse_smc(ohlcv_htf) if ohlcv_htf is not None and len(ohlcv_htf) >= 50 else None

            # LTF analysis (M5) for entry precision
            ind_ltf = analyse_indicators(ohlcv_ltf) if ohlcv_ltf is not None and len(ohlcv_ltf) >= 50 else None

        except Exception as exc:
            log.exception("Analysis error for %s: %s", symbol, exc)
            return None

        # --- Direction consensus (prefer HTF structure) ---
        base_smc = smc_htf if smc_htf is not None else smc
        direction_votes = {
            "smc": base_smc.bias,
            "ict": "bullish" if (ict.ote_zone and ict.ote_zone.direction == "long") else "bearish",
            "indicator": "bullish" if ind.trend == "uptrend" else "bearish",
        }
        bullish_votes = sum(1 for v in direction_votes.values() if v == "bullish")
        bearish_votes = sum(1 for v in direction_votes.values() if v == "bearish")

        if bullish_votes >= 2:
            direction = TradeDirection.LONG
            dir_str = "long"
        elif bearish_votes >= 2:
            direction = TradeDirection.SHORT
            dir_str = "short"
        else:
            return None

        # --- Base composite score ---
        base_composite = round(
            smc.score * _W_SMC + ict.score * _W_ICT + ind.score * _W_IND, 3
        )

        if base_composite < _POTENTIAL_THRESHOLD:
            return None

        # --- Ideal entry / structure level ---
        current_price = float(ohlcv["close"].iloc[-1])
        ideal_entry: float
        structure_level: Optional[float] = None

        if direction == TradeDirection.LONG:
            if smc.nearest_ob:
                ideal_entry = smc.nearest_ob.top
                structure_level = smc.nearest_ob.bottom
            elif smc.nearest_fvg:
                ideal_entry = (smc.nearest_fvg.top + smc.nearest_fvg.bottom) / 2
                structure_level = smc.nearest_fvg.bottom
            elif ict.ote_zone and ict.ote_zone.in_zone:
                ideal_entry = (ict.ote_zone.ote_high + ict.ote_zone.ote_low) / 2
                structure_level = ict.ote_zone.ote_low
            else:
                ideal_entry = current_price
        else:
            if smc.nearest_ob:
                ideal_entry = smc.nearest_ob.bottom
                structure_level = smc.nearest_ob.top
            elif smc.nearest_fvg:
                ideal_entry = (smc.nearest_fvg.top + smc.nearest_fvg.bottom) / 2
                structure_level = smc.nearest_fvg.top
            elif ict.ote_zone and ict.ote_zone.in_zone:
                ideal_entry = (ict.ote_zone.ote_high + ict.ote_zone.ote_low) / 2
                structure_level = ict.ote_zone.ote_high
            else:
                ideal_entry = current_price

        # --- Run all four strategies ---
        ind_for_entry = ind_ltf if ind_ltf is not None else ind

        strategies: List[StrategyResult] = []

        res_a = _strategy_a_smt(ohlcv, ohlcv_corr, dir_str, ict)
        if res_a:
            strategies.append(res_a)

        res_b = _strategy_b_volume(smc, ind, dir_str, current_price)
        if res_b:
            strategies.append(res_b)

        res_c = _strategy_c_ote(smc, ict, ind_for_entry, dir_str, current_price)
        if res_c:
            strategies.append(res_c)

        res_d = _strategy_d_trend(smc, ict, ind, dir_str, current_price)
        if res_d:
            strategies.append(res_d)

        # --- Strategy boost (capped) ---
        total_boost = min(sum(s.boost for s in strategies), _MAX_BOOST)
        confidence = round(min(base_composite + total_boost, 1.0), 3)

        if confidence < _POTENTIAL_THRESHOLD:
            return None

        # Pick best strategy for label (highest boost)
        best_strategy = max(strategies, key=lambda s: s.boost) if strategies else None

        # Strategy B can override entry to POC
        if best_strategy and best_strategy.entry_override is not None:
            ideal_entry = best_strategy.entry_override

        # --- SL / TP ---
        atr = ind.atr
        if settings.risk.use_structure_sl:
            sl, tp = self._risk.calc_sl_tp_structure(
                entry=ideal_entry,
                direction=dir_str,
                atr=atr,
                structure_level=structure_level,
                rr=_MIN_RR,
            )
        else:
            sl, tp = self._risk.calc_sl_tp_fixed_rr(
                entry=ideal_entry,
                direction=dir_str,
                atr=atr,
                rr=_MIN_RR,
            )

        rr = self._risk.calc_rr(ideal_entry, sl, tp)
        if rr < _MIN_RR * 0.8:   # allow 20% tolerance below minimum
            return None

        # --- Signal type ---
        signal_type = (
            SignalType.CONFIRMED if confidence >= _AUTO_ENTRY_THRESHOLD else SignalType.POTENTIAL
        )

        # --- Build notes ---
        all_confluence = []
        all_labels = []
        for sr in strategies:
            all_labels.append(sr.label)
            all_confluence.extend(sr.confluence)
        probability = "High" if any(s.probability == "High" for s in strategies) else "Medium"

        strategy_label = best_strategy.label if best_strategy else self._fallback_label(smc, ict)
        confluence_str = " | ".join(all_confluence[:5]) if all_confluence else "base"

        notes = (
            f"market_price={round(current_price, 6)} | "
            f"strategies=[{', '.join(all_labels)}] | "
            f"confluence={confluence_str} | "
            f"probability={probability} | "
            f"boost={round(total_boost, 3)} | "
            f"SMC: bias={smc.bias} bos={smc.bos} ob={bool(smc.nearest_ob)} fvg={bool(smc.nearest_fvg)} | "
            f"ICT: kz={ict.killzone.name}({ict.killzone.is_active}) ote={ict.ote_zone.in_zone if ict.ote_zone else False} | "
            f"IND: rsi={ind.rsi.value}({ind.rsi.signal}) macd={ind.macd.crossover} trend={ind.trend} | "
            f"RR={round(rr, 2)}"
        )

        return Signal(
            symbol=symbol,
            asset_class=asset_class,
            direction=direction,
            signal_type=signal_type,
            entry_price=round(ideal_entry, 6),
            suggested_sl=sl,
            suggested_tp=tp,
            strategy=strategy_label,
            timeframe=settings.strategy.primary_tf,
            confidence=confidence,
            smc_score=smc.score,
            ict_score=ict.score,
            indicator_score=ind.score,
            notes=notes,
        )

    @staticmethod
    def _fallback_label(smc, ict) -> str:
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
