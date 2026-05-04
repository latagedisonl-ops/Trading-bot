"""
Technical Indicators – secondary confirmation filters.

Implements:
  - RSI  (Relative Strength Index)
  - MACD (Moving Average Convergence Divergence)
  - Volume Profile (price-volume histogram → POC, VAH, VAL)
  - ATR  (Average True Range – used for dynamic SL sizing)
  - EMA  (Exponential Moving Average – trend filter)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class RSIResult:
    value: float
    signal: str      # "oversold" | "overbought" | "neutral"
    divergence: bool = False


@dataclass
class MACDResult:
    macd_line: float
    signal_line: float
    histogram: float
    crossover: str   # "bullish" | "bearish" | "none"
    above_zero: bool = False


@dataclass
class VolumeProfile:
    poc: float          # Point of Control (highest volume price)
    vah: float          # Value Area High (70% of volume)
    val: float          # Value Area Low
    profile: Dict[float, float] = None  # price → volume


@dataclass
class IndicatorResult:
    rsi: RSIResult
    macd: MACDResult
    atr: float
    ema_20: float
    ema_50: float
    ema_200: float
    sma_50: float
    sma_200: float
    volume_profile: Optional[VolumeProfile]
    trend: str          # "uptrend" | "downtrend" | "sideways"
    score: float        # 0-1 confirmation score


# ---------------------------------------------------------------------------
# RSI
# ---------------------------------------------------------------------------

def calc_rsi(closes: np.ndarray, period: int = 14) -> float:
    if len(closes) < period + 1:
        return 50.0

    deltas = np.diff(closes)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)

    avg_gain = np.mean(gains[:period])
    avg_loss = np.mean(losses[:period])

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - (100 / (1 + rs)), 2)


def check_rsi_divergence(closes: np.ndarray, rsi_series: List[float], lookback: int = 10) -> bool:
    """Bullish divergence: price makes lower low, RSI makes higher low."""
    if len(closes) < lookback or len(rsi_series) < lookback:
        return False
    price_lower_low = closes[-1] < closes[-lookback]
    rsi_higher_low = rsi_series[-1] > rsi_series[-lookback]
    return price_lower_low and rsi_higher_low


def analyse_rsi(df: pd.DataFrame, period: int = 14, oversold: float = 30, overbought: float = 70) -> RSIResult:
    closes = df["close"].values
    rsi_vals = [calc_rsi(closes[:i], period) for i in range(period + 1, len(closes) + 1)]
    current_rsi = rsi_vals[-1] if rsi_vals else 50.0

    if current_rsi <= oversold:
        signal = "oversold"
    elif current_rsi >= overbought:
        signal = "overbought"
    else:
        signal = "neutral"

    divergence = check_rsi_divergence(closes, rsi_vals)

    return RSIResult(value=round(current_rsi, 2), signal=signal, divergence=divergence)


# ---------------------------------------------------------------------------
# MACD
# ---------------------------------------------------------------------------

def _ema(values: np.ndarray, period: int) -> np.ndarray:
    alpha = 2 / (period + 1)
    result = np.zeros_like(values, dtype=float)
    result[0] = values[0]
    for i in range(1, len(values)):
        result[i] = alpha * values[i] + (1 - alpha) * result[i - 1]
    return result


def analyse_macd(
    df: pd.DataFrame,
    fast: int = 12,
    slow: int = 26,
    signal_period: int = 9,
) -> MACDResult:
    closes = df["close"].values
    if len(closes) < slow + signal_period:
        return MACDResult(0, 0, 0, "none")

    ema_fast = _ema(closes, fast)
    ema_slow = _ema(closes, slow)
    macd_line_arr = ema_fast - ema_slow
    signal_line_arr = _ema(macd_line_arr, signal_period)
    histogram_arr = macd_line_arr - signal_line_arr

    ml = macd_line_arr[-1]
    sl = signal_line_arr[-1]
    hist = histogram_arr[-1]
    prev_hist = histogram_arr[-2] if len(histogram_arr) > 1 else 0

    if hist > 0 and prev_hist <= 0:
        crossover = "bullish"
    elif hist < 0 and prev_hist >= 0:
        crossover = "bearish"
    else:
        crossover = "none"

    return MACDResult(
        macd_line=round(float(ml), 6),
        signal_line=round(float(sl), 6),
        histogram=round(float(hist), 6),
        crossover=crossover,
        above_zero=float(ml) > 0,
    )


# ---------------------------------------------------------------------------
# ATR
# ---------------------------------------------------------------------------

def calc_atr(df: pd.DataFrame, period: int = 14) -> float:
    highs = df["high"].values
    lows = df["low"].values
    closes = df["close"].values

    tr = np.maximum(highs[1:] - lows[1:],
         np.maximum(abs(highs[1:] - closes[:-1]),
                    abs(lows[1:] - closes[:-1])))
    if len(tr) < period:
        return float(np.mean(tr)) if len(tr) > 0 else 0.0

    atr = np.mean(tr[-period:])
    return round(float(atr), 6)


# ---------------------------------------------------------------------------
# EMA
# ---------------------------------------------------------------------------

def calc_ema_series(closes: np.ndarray, period: int) -> float:
    if len(closes) < period:
        return float(np.mean(closes))
    return float(_ema(closes, period)[-1])


def calc_sma(closes: np.ndarray, period: int) -> float:
    if len(closes) < period:
        return float(np.mean(closes))
    return float(np.mean(closes[-period:]))


# ---------------------------------------------------------------------------
# Volume Profile
# ---------------------------------------------------------------------------

def calc_volume_profile(df: pd.DataFrame, bins: int = 24) -> VolumeProfile:
    price_min = df["low"].min()
    price_max = df["high"].max()
    bin_edges = np.linspace(price_min, price_max, bins + 1)
    bin_centers = (bin_edges[:-1] + bin_edges[1:]) / 2

    volume_per_bin = np.zeros(bins)
    for _, row in df.iterrows():
        candle_bins = np.where((bin_centers >= row["low"]) & (bin_centers <= row["high"]))[0]
        if len(candle_bins) > 0:
            vol_share = row["volume"] / len(candle_bins)
            volume_per_bin[candle_bins] += vol_share

    poc_idx = int(np.argmax(volume_per_bin))
    poc = bin_centers[poc_idx]

    # Value Area: accumulate from POC outward until 70% of total volume
    total_vol = volume_per_bin.sum()
    target = total_vol * 0.70
    accumulated = volume_per_bin[poc_idx]
    lo_idx, hi_idx = poc_idx, poc_idx

    while accumulated < target:
        lo_expand = volume_per_bin[lo_idx - 1] if lo_idx > 0 else 0
        hi_expand = volume_per_bin[hi_idx + 1] if hi_idx < bins - 1 else 0
        if lo_expand == 0 and hi_expand == 0:
            break
        if lo_expand >= hi_expand and lo_idx > 0:
            lo_idx -= 1
            accumulated += volume_per_bin[lo_idx]
        elif hi_idx < bins - 1:
            hi_idx += 1
            accumulated += volume_per_bin[hi_idx]
        else:
            break

    profile = {round(float(bin_centers[i]), 5): round(float(volume_per_bin[i]), 2) for i in range(bins)}

    return VolumeProfile(
        poc=round(float(poc), 5),
        vah=round(float(bin_centers[hi_idx]), 5),
        val=round(float(bin_centers[lo_idx]), 5),
        profile=profile,
    )


# ---------------------------------------------------------------------------
# Public analyser
# ---------------------------------------------------------------------------

def analyse_indicators(df: pd.DataFrame, config=None) -> IndicatorResult:
    from backend.core.config import settings as _cfg
    cfg = config or _cfg.strategy

    closes = df["close"].values

    rsi = analyse_rsi(df, cfg.rsi_period, cfg.rsi_oversold, cfg.rsi_overbought)
    macd = analyse_macd(df, cfg.macd_fast, cfg.macd_slow, cfg.macd_signal)
    atr = calc_atr(df)

    ema20 = calc_ema_series(closes, 20)
    ema50 = calc_ema_series(closes, 50)
    ema200 = calc_ema_series(closes, 200)
    sma50 = calc_sma(closes, 50)
    sma200 = calc_sma(closes, 200)

    current = float(closes[-1])
    if current > ema20 > ema50:
        trend = "uptrend"
    elif current < ema20 < ema50:
        trend = "downtrend"
    else:
        trend = "sideways"

    vp = None
    if "volume" in df.columns and df["volume"].sum() > 0:
        try:
            vp = calc_volume_profile(df, cfg.volume_profile_bins)
        except Exception:
            pass

    # --- Score ---
    score = 0.0
    if trend == "uptrend" and rsi.signal == "oversold":
        score += 0.4
    elif trend == "downtrend" and rsi.signal == "overbought":
        score += 0.4
    if macd.crossover in ("bullish", "bearish"):
        score += 0.3
    if rsi.divergence:
        score += 0.2
    if vp and abs(current - vp.poc) / vp.poc < 0.005:
        score += 0.1     # price at POC = confluence
    score = min(score, 1.0)

    return IndicatorResult(
        rsi=rsi,
        macd=macd,
        atr=atr,
        ema_20=round(ema20, 5),
        ema_50=round(ema50, 5),
        ema_200=round(ema200, 5),
        sma_50=round(sma50, 5),
        sma_200=round(sma200, 5),
        volume_profile=vp,
        trend=trend,
        score=round(score, 3),
    )
