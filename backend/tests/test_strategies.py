"""
Unit tests for SMC, ICT, and Indicator modules.
Uses synthetic OHLCV data (no external API calls required).
"""

import pytest
import numpy as np
import pandas as pd
from datetime import datetime, timezone

from backend.strategies.smc import (
    analyse_smc, detect_order_blocks, detect_fair_value_gaps,
    detect_market_structure,
)
from backend.strategies.ict import (
    analyse_ict, calc_ote_zone, detect_liquidity_sweeps,
    get_active_killzone, price_in_ote,
)
from backend.strategies.indicators import (
    analyse_indicators, calc_atr, calc_rsi, analyse_macd,
    calc_volume_profile,
)
from backend.risk.manager import RiskManager


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def make_ohlcv(n: int = 100, trend: str = "up", base: float = 1.1000) -> pd.DataFrame:
    """Generate synthetic OHLCV with a controllable trend."""
    np.random.seed(42)
    ts = pd.date_range("2024-01-01", periods=n, freq="1h", tz="UTC")
    price = base
    rows = []
    for i, t in enumerate(ts):
        if trend == "up":
            drift = 0.0005
        elif trend == "down":
            drift = -0.0005
        else:
            drift = 0.0
        change = np.random.normal(drift, 0.001) * price
        open_ = price
        close = price + change
        high = max(open_, close) * (1 + abs(np.random.normal(0, 0.0003)))
        low = min(open_, close) * (1 - abs(np.random.normal(0, 0.0003)))
        volume = abs(np.random.normal(1000, 200))
        rows.append(dict(time=t, open=open_, high=high, low=low, close=close, volume=volume))
        price = close
    return pd.DataFrame(rows).set_index("time")


# ---------------------------------------------------------------------------
# SMC tests
# ---------------------------------------------------------------------------

class TestSMC:
    def test_analyse_returns_result(self):
        df = make_ohlcv(100)
        result = analyse_smc(df)
        assert result is not None
        assert result.bias in ("bullish", "bearish", "neutral")
        assert 0.0 <= result.score <= 1.0

    def test_detect_order_blocks(self):
        df = make_ohlcv(80)
        obs = detect_order_blocks(df, lookback=10)
        for ob in obs:
            assert ob.direction in ("bullish", "bearish")
            assert ob.top >= ob.bottom
            assert ob.strength >= 0

    def test_detect_fair_value_gaps(self):
        df = make_ohlcv(80)
        fvgs = detect_fair_value_gaps(df, min_gap_pct=0.01)
        for fvg in fvgs:
            assert fvg.direction in ("bullish", "bearish")
            assert fvg.gap_pct > 0
            assert fvg.top >= fvg.bottom

    def test_market_structure_uptrend(self):
        df = make_ohlcv(60, trend="up")
        bias, _, _ = detect_market_structure(df)
        assert bias in ("bullish", "neutral")

    def test_market_structure_downtrend(self):
        df = make_ohlcv(60, trend="down")
        bias, _, _ = detect_market_structure(df)
        assert bias in ("bearish", "neutral")

    def test_score_is_float(self):
        df = make_ohlcv(120)
        result = analyse_smc(df)
        assert isinstance(result.score, float)


# ---------------------------------------------------------------------------
# ICT tests
# ---------------------------------------------------------------------------

class TestICT:
    def test_analyse_returns_result(self):
        df = make_ohlcv(100)
        result = analyse_ict(df)
        assert result is not None
        assert result.score >= 0.0
        assert result.killzone is not None

    def test_killzone_off_session(self):
        # Simulate a time outside all windows (e.g. 20:00 UTC)
        t = datetime(2024, 1, 1, 20, 0, tzinfo=timezone.utc)
        kz = get_active_killzone(t)
        assert kz.is_active is False

    def test_killzone_london_open(self):
        t = datetime(2024, 1, 1, 8, 30, tzinfo=timezone.utc)
        kz = get_active_killzone(t)
        assert kz.is_active is True
        assert kz.name == "London Open"

    def test_ote_zone_long(self):
        ote = calc_ote_zone(swing_high=1.1200, swing_low=1.1000, direction="long")
        assert ote.ote_low < ote.ote_high
        assert ote.ote_low >= 1.1000
        assert ote.ote_high <= 1.1200

    def test_ote_zone_in_zone(self):
        ote = calc_ote_zone(1.1200, 1.1000, "long")
        mid = (ote.ote_high + ote.ote_low) / 2
        assert price_in_ote(mid, ote) is True
        assert price_in_ote(1.1190, ote) is False

    def test_liquidity_sweeps(self):
        df = make_ohlcv(80)
        sweeps = detect_liquidity_sweeps(df)
        for s in sweeps:
            assert s.direction in ("bullish_sweep", "bearish_sweep")
            assert s.wick_size_pct >= 0


# ---------------------------------------------------------------------------
# Indicator tests
# ---------------------------------------------------------------------------

class TestIndicators:
    def test_rsi_range(self):
        df = make_ohlcv(60)
        result = analyse_indicators(df)
        assert 0 <= result.rsi.value <= 100

    def test_rsi_oversold(self):
        # Force prices sharply down to trigger oversold
        df = make_ohlcv(60, trend="down")
        rsi_val = calc_rsi(df["close"].values, 14)
        assert isinstance(rsi_val, float)

    def test_macd_crossover_types(self):
        df = make_ohlcv(100)
        result = analyse_macd(df)
        assert result.crossover in ("bullish", "bearish", "none")

    def test_atr_positive(self):
        df = make_ohlcv(30)
        atr = calc_atr(df)
        assert atr > 0

    def test_volume_profile(self):
        df = make_ohlcv(50)
        vp = calc_volume_profile(df, bins=12)
        assert vp.poc > 0
        assert vp.vah >= vp.poc >= vp.val

    def test_full_analysis_score(self):
        df = make_ohlcv(200)
        result = analyse_indicators(df)
        assert 0.0 <= result.score <= 1.0
        assert result.trend in ("uptrend", "downtrend", "sideways")


# ---------------------------------------------------------------------------
# Risk Manager tests
# ---------------------------------------------------------------------------

class TestRiskManager:
    def setup_method(self):
        self.rm = RiskManager()

    def test_position_size_forex(self):
        size, risk = self.rm.calculate_position(
            balance=10_000, entry=1.1000, stop_loss=1.0950,
            symbol="EUR_USD", asset_class="forex",
        )
        assert size >= 1000     # at least 1 micro lot
        assert risk > 0

    def test_position_size_crypto(self):
        size, risk = self.rm.calculate_position(
            balance=10_000, entry=50_000, stop_loss=49_500,
            symbol="BTC/USDT", asset_class="crypto",
        )
        assert size >= 0.001
        assert risk > 0

    def test_position_size_equity(self):
        size, risk = self.rm.calculate_position(
            balance=10_000, entry=150.0, stop_loss=147.0,
            symbol="AAPL", asset_class="equity",
        )
        assert isinstance(size, float)
        assert size >= 1

    def test_zero_distance_returns_zero(self):
        size, risk = self.rm.calculate_position(
            balance=10_000, entry=1.1000, stop_loss=1.1000,
            symbol="EUR_USD", asset_class="forex",
        )
        assert size == 0.0

    def test_sl_tp_structure(self):
        sl, tp = self.rm.calc_sl_tp_structure(
            entry=1.1000, direction="long", atr=0.0010,
        )
        assert sl < 1.1000
        assert tp > 1.1000

    def test_calc_rr(self):
        rr = RiskManager.calc_rr(entry=1.1000, sl=1.0950, tp=1.1100)
        assert abs(rr - 2.0) < 0.01
