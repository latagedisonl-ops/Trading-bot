"""
Smart Money Concepts (SMC) Strategy Module

Detects:
  1. Order Blocks (OB)  – last down-candle before a bullish impulse / last up-candle before bearish impulse
  2. Breaker Blocks     – invalidated OBs that price retraces into (role reversal)
  3. Fair Value Gaps    – imbalance between candle[i-1].high and candle[i+1].low (bullish)
                          or candle[i-1].low and candle[i+1].high (bearish)
  4. Market Structure   – Higher Highs / Higher Lows (bullish) / Lower Highs / Lower Lows (bearish)
  5. Break of Structure / Change of Character (BOS / CHoCH)

All functions accept a pandas DataFrame with OHLCV columns:
  open, high, low, close, volume   (index = datetime)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class OrderBlock:
    index: int
    timestamp: pd.Timestamp
    direction: str          # "bullish" | "bearish"
    top: float
    bottom: float
    is_breaker: bool = False
    mitigated: bool = False
    strength: float = 0.0   # impulse move size in % after the OB


@dataclass
class FairValueGap:
    index: int
    timestamp: pd.Timestamp
    direction: str          # "bullish" | "bearish"
    top: float
    bottom: float
    gap_pct: float
    filled: bool = False


@dataclass
class SMCAnalysis:
    bias: str                          # "bullish" | "bearish" | "neutral"
    bos: bool = False
    choch: bool = False
    order_blocks: List[OrderBlock] = field(default_factory=list)
    breaker_blocks: List[OrderBlock] = field(default_factory=list)
    fair_value_gaps: List[FairValueGap] = field(default_factory=list)
    nearest_ob: Optional[OrderBlock] = None
    nearest_fvg: Optional[FairValueGap] = None
    score: float = 0.0                 # 0-1 composite SMC score


# ---------------------------------------------------------------------------
# Core detection functions
# ---------------------------------------------------------------------------

def detect_market_structure(df: pd.DataFrame, swing_len: int = 5) -> Tuple[str, bool, bool]:
    """
    Returns (bias, bos, choch).

    Uses a simple pivot-high / pivot-low method over `swing_len` bars.
    """
    highs = df["high"].values
    lows = df["low"].values
    n = len(df)

    pivot_highs: List[Tuple[int, float]] = []
    pivot_lows: List[Tuple[int, float]] = []

    for i in range(swing_len, n - swing_len):
        if highs[i] == highs[i - swing_len: i + swing_len + 1].max():
            pivot_highs.append((i, highs[i]))
        if lows[i] == lows[i - swing_len: i + swing_len + 1].min():
            pivot_lows.append((i, lows[i]))

    if len(pivot_highs) < 2 or len(pivot_lows) < 2:
        return "neutral", False, False

    last_hh = pivot_highs[-1][1]
    prev_hh = pivot_highs[-2][1]
    last_ll = pivot_lows[-1][1]
    prev_ll = pivot_lows[-2][1]

    bullish_structure = last_hh > prev_hh and last_ll > prev_ll
    bearish_structure = last_hh < prev_hh and last_ll < prev_ll

    current_close = df["close"].iloc[-1]

    # BOS: price closes beyond the last swing high/low
    bos = False
    if bullish_structure and current_close > pivot_highs[-1][1]:
        bos = True
    elif bearish_structure and current_close < pivot_lows[-1][1]:
        bos = True

    # CHoCH: structure shifts contrary to recent bias
    choch = False
    if bullish_structure and current_close < pivot_lows[-1][1]:
        choch = True
    elif bearish_structure and current_close > pivot_highs[-1][1]:
        choch = True

    if bullish_structure:
        bias = "bullish"
    elif bearish_structure:
        bias = "bearish"
    else:
        bias = "neutral"

    return bias, bos, choch


def detect_order_blocks(
    df: pd.DataFrame,
    lookback: int = 20,
    min_impulse_pct: float = 0.3,
) -> List[OrderBlock]:
    """
    Identifies the last bearish candle before a strong bullish impulse (bullish OB)
    and the last bullish candle before a strong bearish impulse (bearish OB).
    """
    obs: List[OrderBlock] = []
    closes = df["close"].values
    opens = df["open"].values
    highs = df["high"].values
    lows = df["low"].values
    n = len(df)

    for i in range(lookback, n - 3):
        # Bullish OB: bearish candle followed by a strong upward move
        if closes[i] < opens[i]:   # bearish candle
            move = (closes[i + 3] - closes[i]) / closes[i] * 100
            if move >= min_impulse_pct:
                strength = abs(move)
                obs.append(OrderBlock(
                    index=i,
                    timestamp=df.index[i],
                    direction="bullish",
                    top=opens[i],       # top of bearish candle body
                    bottom=closes[i],   # bottom of bearish candle body
                    strength=strength,
                ))

        # Bearish OB: bullish candle followed by a strong downward move
        if closes[i] > opens[i]:   # bullish candle
            move = (closes[i] - closes[i + 3]) / closes[i] * 100
            if move >= min_impulse_pct:
                strength = abs(move)
                obs.append(OrderBlock(
                    index=i,
                    timestamp=df.index[i],
                    direction="bearish",
                    top=closes[i],      # top of bullish candle body
                    bottom=opens[i],    # bottom of bullish candle body
                    strength=strength,
                ))

    # Mark mitigated OBs (price traded through them)
    current_price = closes[-1]
    for ob in obs:
        if ob.direction == "bullish" and current_price < ob.bottom:
            ob.mitigated = True
        elif ob.direction == "bearish" and current_price > ob.top:
            ob.mitigated = True

    return obs


def detect_breaker_blocks(obs: List[OrderBlock], df: pd.DataFrame) -> List[OrderBlock]:
    """
    A breaker block is a mitigated OB that price retraces back into.
    It acts as a support ↔ resistance flip.
    """
    breakers: List[OrderBlock] = []
    current_price = df["close"].iloc[-1]

    for ob in obs:
        if not ob.mitigated:
            continue
        # After being broken, price comes back to test it
        if ob.direction == "bullish":
            if ob.bottom <= current_price <= ob.top * 1.005:
                bb = OrderBlock(**ob.__dict__)
                bb.is_breaker = True
                bb.direction = "bearish"   # now acts as resistance
                breakers.append(bb)
        else:
            if ob.bottom * 0.995 <= current_price <= ob.top:
                bb = OrderBlock(**ob.__dict__)
                bb.is_breaker = True
                bb.direction = "bullish"   # now acts as support
                breakers.append(bb)

    return breakers


def detect_fair_value_gaps(
    df: pd.DataFrame,
    min_gap_pct: float = 0.05,
) -> List[FairValueGap]:
    """
    Bullish FVG:  candle[i-1].high < candle[i+1].low   (gap between them)
    Bearish FVG:  candle[i-1].low  > candle[i+1].high
    """
    fvgs: List[FairValueGap] = []
    highs = df["high"].values
    lows = df["low"].values
    n = len(df)

    for i in range(1, n - 1):
        # Bullish FVG
        if lows[i + 1] > highs[i - 1]:
            gap = lows[i + 1] - highs[i - 1]
            gap_pct = gap / highs[i - 1] * 100
            if gap_pct >= min_gap_pct:
                fvgs.append(FairValueGap(
                    index=i,
                    timestamp=df.index[i],
                    direction="bullish",
                    top=lows[i + 1],
                    bottom=highs[i - 1],
                    gap_pct=round(gap_pct, 4),
                ))

        # Bearish FVG
        if highs[i + 1] < lows[i - 1]:
            gap = lows[i - 1] - highs[i + 1]
            gap_pct = gap / lows[i - 1] * 100
            if gap_pct >= min_gap_pct:
                fvgs.append(FairValueGap(
                    index=i,
                    timestamp=df.index[i],
                    direction="bearish",
                    top=lows[i - 1],
                    bottom=highs[i + 1],
                    gap_pct=round(gap_pct, 4),
                ))

    # Mark filled FVGs
    current_price = df["close"].iloc[-1]
    for fvg in fvgs:
        if fvg.bottom <= current_price <= fvg.top:
            fvg.filled = True

    return fvgs


def _nearest_untested(items, current_price: float, direction: str):
    """Return the closest un-mitigated / un-filled SMC level to current price."""
    candidates = [x for x in items if not getattr(x, "mitigated", False) and not getattr(x, "filled", False) and x.direction == direction]
    if not candidates:
        return None
    return min(candidates, key=lambda x: abs(((x.top + x.bottom) / 2) - current_price))


# ---------------------------------------------------------------------------
# Public analyser
# ---------------------------------------------------------------------------

def analyse_smc(df: pd.DataFrame, config=None) -> SMCAnalysis:
    """
    Full SMC analysis pipeline.
    Returns SMCAnalysis with a composite score (0-1).
    """
    from backend.core.config import settings as _cfg
    cfg = config or _cfg.strategy

    bias, bos, choch = detect_market_structure(df)
    obs = detect_order_blocks(df, lookback=cfg.ob_lookback)
    breakers = detect_breaker_blocks(obs, df)
    fvgs = detect_fair_value_gaps(df, min_gap_pct=cfg.fvg_min_gap_pct)

    current_price = df["close"].iloc[-1]
    nearest_ob = _nearest_untested(obs, current_price, bias)
    nearest_fvg = _nearest_untested(fvgs, current_price, bias)

    # --- Score components (0-1 each) ---
    score_bias = 0.3 if bias != "neutral" else 0.0
    score_bos = 0.2 if bos else 0.0
    score_choch = 0.1 if choch else 0.0
    score_ob = 0.2 if nearest_ob else 0.0
    score_fvg = 0.2 if nearest_fvg else 0.0
    score = min(score_bias + score_bos + score_choch + score_ob + score_fvg, 1.0)

    return SMCAnalysis(
        bias=bias,
        bos=bos,
        choch=choch,
        order_blocks=[o for o in obs if not o.mitigated],
        breaker_blocks=breakers,
        fair_value_gaps=[f for f in fvgs if not f.filled],
        nearest_ob=nearest_ob,
        nearest_fvg=nearest_fvg,
        score=round(score, 3),
    )
