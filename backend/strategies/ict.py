"""
ICT (Inner Circle Trader) Strategy Module

Implements:
  1. Power of 3 (PO3) – Accumulation / Manipulation / Distribution phases
  2. Killzones        – London Open, New York Open, Asian session windows
  3. Liquidity Sweeps – Equal highs/lows and stop-hunt wicks
  4. Optimal Trade Entry (OTE) – Fibonacci retracement 61.8-78.6% of a swing
  5. Displacement     – Strong candles away from OTE that signal entry
  6. Midnight Open / 4H candle alignment helpers
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import List, Optional, Tuple

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class Killzone:
    name: str
    is_active: bool
    session_high: Optional[float] = None
    session_low: Optional[float] = None


@dataclass
class LiquiditySweep:
    index: int
    timestamp: pd.Timestamp
    direction: str        # "bullish_sweep" | "bearish_sweep"
    swept_level: float
    wick_size_pct: float
    reversed: bool = False  # True if candle closed back inside the range


@dataclass
class OTEZone:
    swing_high: float
    swing_low: float
    ote_high: float       # 61.8% retrace
    ote_low: float        # 78.6% retrace
    direction: str        # "long" | "short"
    in_zone: bool = False


@dataclass
class PowerOf3:
    phase: str            # "accumulation" | "manipulation" | "distribution" | "unknown"
    manipulation_high: Optional[float] = None
    manipulation_low: Optional[float] = None
    expansion_target: Optional[float] = None


@dataclass
class ICTAnalysis:
    killzone: Killzone
    liquidity_sweeps: List[LiquiditySweep] = field(default_factory=list)
    ote_zone: Optional[OTEZone] = None
    power_of_3: PowerOf3 = field(default_factory=lambda: PowerOf3(phase="unknown"))
    displacement_detected: bool = False
    score: float = 0.0    # 0-1 composite ICT score


# ---------------------------------------------------------------------------
# Killzone detection
# ---------------------------------------------------------------------------

# Hours in UTC. EST = UTC-5, EDT = UTC-4.
# London Open  02:00-05:00 EST → 07:00-10:00 UTC
# New York Open 08:00-11:00 EST → 13:00-16:00 UTC
_KILLZONES = {
    "London Open":   (7, 10),
    "New York Open": (13, 16),
    "Asian":         (0, 3),
    "London Close":  (15, 17),
}


def get_active_killzone(now: Optional[datetime] = None) -> Killzone:
    if now is None:
        now = datetime.now(timezone.utc)
    hour = now.hour

    for name, (start, end) in _KILLZONES.items():
        if start <= hour < end:
            return Killzone(name=name, is_active=True)

    return Killzone(name="Off-session", is_active=False)


def get_session_range(df: pd.DataFrame, session: str = "London Open") -> Tuple[float, float]:
    """Return high/low of candles within the named session window."""
    start_h, end_h = _KILLZONES.get(session, (0, 24))
    mask = (df.index.hour >= start_h) & (df.index.hour < end_h)
    session_df = df[mask]
    if session_df.empty:
        return df["high"].iloc[-1], df["low"].iloc[-1]
    return session_df["high"].max(), session_df["low"].min()


# ---------------------------------------------------------------------------
# Liquidity sweep detection
# ---------------------------------------------------------------------------

def detect_liquidity_sweeps(
    df: pd.DataFrame,
    lookback: int = 30,
    tolerance_pct: float = 0.02,
    min_wick_pct: float = 0.05,
) -> List[LiquiditySweep]:
    """
    Detects equal highs/lows (liquidity pools) and wicks that breach them.
    A sweep is a candle whose wick exceeds the pool level but the body does not close there.
    """
    sweeps: List[LiquiditySweep] = []
    highs = df["high"].values
    lows = df["low"].values
    closes = df["close"].values
    opens = df["open"].values
    n = len(df)

    for i in range(lookback, n):
        # Build equal-high / equal-low pools from prior bars
        window_h = highs[i - lookback: i]
        window_l = lows[i - lookback: i]
        pool_high = window_h.max()
        pool_low = window_l.min()

        # Bearish sweep: wick above equal highs, closes back below
        if highs[i] > pool_high * (1 + tolerance_pct / 100):
            wick = highs[i] - max(opens[i], closes[i])
            range_ = highs[i] - lows[i] if highs[i] - lows[i] > 0 else 1e-9
            wick_pct = wick / range_ * 100
            closed_inside = closes[i] < pool_high
            if wick_pct >= min_wick_pct:
                sweeps.append(LiquiditySweep(
                    index=i,
                    timestamp=df.index[i],
                    direction="bearish_sweep",
                    swept_level=pool_high,
                    wick_size_pct=round(wick_pct, 2),
                    reversed=closed_inside,
                ))

        # Bullish sweep: wick below equal lows, closes back above
        if lows[i] < pool_low * (1 - tolerance_pct / 100):
            wick = min(opens[i], closes[i]) - lows[i]
            range_ = highs[i] - lows[i] if highs[i] - lows[i] > 0 else 1e-9
            wick_pct = wick / range_ * 100
            closed_inside = closes[i] > pool_low
            if wick_pct >= min_wick_pct:
                sweeps.append(LiquiditySweep(
                    index=i,
                    timestamp=df.index[i],
                    direction="bullish_sweep",
                    swept_level=pool_low,
                    wick_size_pct=round(wick_pct, 2),
                    reversed=closed_inside,
                ))

    return sweeps


# ---------------------------------------------------------------------------
# Optimal Trade Entry (OTE) – Fibonacci retracement
# ---------------------------------------------------------------------------

_FIB_OTE_HIGH = 0.618
_FIB_OTE_LOW = 0.786


def calc_ote_zone(
    swing_high: float,
    swing_low: float,
    direction: str,
) -> OTEZone:
    """
    For a bullish OTE: draw fib from swing_low to swing_high,
    OTE is the 61.8% → 78.6% retracement zone (price pulling back to buy).
    For a bearish OTE: draw fib from swing_high to swing_low,
    OTE is the 61.8% → 78.6% retracement zone (price pulling back to sell).
    """
    range_ = swing_high - swing_low
    if direction == "long":
        ote_high = swing_high - range_ * _FIB_OTE_HIGH   # 61.8% retrace
        ote_low = swing_high - range_ * _FIB_OTE_LOW     # 78.6% retrace
    else:
        ote_high = swing_low + range_ * _FIB_OTE_LOW
        ote_low = swing_low + range_ * _FIB_OTE_HIGH

    return OTEZone(
        swing_high=swing_high,
        swing_low=swing_low,
        ote_high=max(ote_high, ote_low),
        ote_low=min(ote_high, ote_low),
        direction=direction,
    )


def price_in_ote(price: float, ote: OTEZone) -> bool:
    return ote.ote_low <= price <= ote.ote_high


# ---------------------------------------------------------------------------
# Power of 3 detection
# ---------------------------------------------------------------------------

def detect_power_of_3(df: pd.DataFrame) -> PowerOf3:
    """
    Simplified PO3 on the last session's candles:
      - Accumulation: narrow range early in session
      - Manipulation: liquidity sweep / spike
      - Distribution: strong directional move after sweep
    Uses the last 20 candles as a proxy session.
    """
    session = df.iloc[-20:]
    session_range = session["high"].max() - session["low"].min()
    first_third = session.iloc[:7]
    mid_third = session.iloc[7:14]
    last_third = session.iloc[14:]

    acc_range = first_third["high"].max() - first_third["low"].min()
    mid_range = mid_third["high"].max() - mid_third["low"].min()
    dist_range = last_third["high"].max() - last_third["low"].min()

    acc_narrow = acc_range < session_range * 0.3
    mid_spike = mid_range > acc_range * 1.5
    dist_move = dist_range > mid_range * 0.8

    if acc_narrow and mid_spike and dist_move:
        # Determine direction of distribution
        close_start = first_third["close"].iloc[0]
        close_end = last_third["close"].iloc[-1]
        if close_end > close_start:
            expansion = last_third["high"].max() + (dist_range * 0.5)
        else:
            expansion = last_third["low"].min() - (dist_range * 0.5)

        return PowerOf3(
            phase="distribution",
            manipulation_high=mid_third["high"].max(),
            manipulation_low=mid_third["low"].min(),
            expansion_target=round(expansion, 5),
        )

    if acc_narrow and mid_spike:
        return PowerOf3(
            phase="manipulation",
            manipulation_high=mid_third["high"].max(),
            manipulation_low=mid_third["low"].min(),
        )

    if acc_narrow:
        return PowerOf3(phase="accumulation")

    return PowerOf3(phase="unknown")


# ---------------------------------------------------------------------------
# Displacement candle
# ---------------------------------------------------------------------------

def detect_displacement(df: pd.DataFrame, threshold_pct: float = 0.15) -> bool:
    """
    Displacement = a large-bodied candle (body > threshold_pct of range)
    that closes decisively away from a liquidity zone.
    Signals smart money stepping in.
    """
    if len(df) < 3:
        return False

    last = df.iloc[-1]
    body = abs(last["close"] - last["open"])
    range_ = last["high"] - last["low"]
    if range_ == 0:
        return False

    body_pct = body / range_ * 100
    return body_pct >= threshold_pct * 100


# ---------------------------------------------------------------------------
# Public analyser
# ---------------------------------------------------------------------------

def analyse_ict(df: pd.DataFrame, now: Optional[datetime] = None) -> ICTAnalysis:
    """Full ICT analysis pipeline. Returns ICTAnalysis with a composite score."""
    killzone = get_active_killzone(now)
    sweeps = detect_liquidity_sweeps(df)
    po3 = detect_power_of_3(df)
    displacement = detect_displacement(df)

    # Derive OTE from recent swing
    highs = df["high"].values
    lows = df["low"].values
    lookback = min(50, len(df))
    swing_high = highs[-lookback:].max()
    swing_low = lows[-lookback:].min()
    current = df["close"].iloc[-1]

    # Determine tentative direction from PO3 / structure
    if po3.phase == "distribution":
        direction = "long" if current > (swing_high + swing_low) / 2 else "short"
    else:
        direction = "long"

    ote = calc_ote_zone(swing_high, swing_low, direction)
    ote.in_zone = price_in_ote(current, ote)

    # Recent confirmed sweeps (last 5 candles)
    recent_sweeps = [s for s in sweeps if s.index >= len(df) - 5]

    # --- Score ---
    score = 0.0
    if killzone.is_active:
        score += 0.3
    if recent_sweeps and any(s.reversed for s in recent_sweeps):
        score += 0.3
    if ote.in_zone:
        score += 0.2
    if displacement:
        score += 0.1
    if po3.phase in ("manipulation", "distribution"):
        score += 0.1
    score = min(score, 1.0)

    return ICTAnalysis(
        killzone=killzone,
        liquidity_sweeps=sweeps[-10:],   # keep last 10
        ote_zone=ote,
        power_of_3=po3,
        displacement_detected=displacement,
        score=round(score, 3),
    )
