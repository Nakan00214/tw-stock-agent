"""Tests for deterministic technical indicators computation."""

from tw_stock_agent.analysis.indicators import compute_technicals


def _make_uptrend_bars(count: int = 70) -> list[dict]:
    bars = []
    price = 100.0
    for i in range(count):
        price += 0.8
        bars.append(
            {
                "date": f"2026-09-{(i % 28) + 1:02d}",
                "open": price - 0.4,
                "high": price + 1.0,
                "low": price - 0.8,
                "close": price,
                "volume": 1_000_000 if i < count - 1 else 2_000_000,
            }
        )
    return bars


def test_compute_technicals_uptrend() -> None:
    bars = _make_uptrend_bars(70)
    snap = compute_technicals(bars)
    assert snap is not None
    assert snap.sma5 is not None and snap.sma20 is not None and snap.sma60 is not None
    assert snap.close > snap.sma5 > snap.sma20 > snap.sma60
    assert snap.rsi14 is not None and snap.rsi14 > 70
    assert snap.macd is not None and snap.macd > 0
    assert snap.atr14 is not None and snap.atr14 > 0
    assert snap.volume_ratio_20d is not None and snap.volume_ratio_20d > 1.8
    assert snap.bb_upper is not None and snap.bb_lower is not None


def test_compute_technicals_short_series_returns_none() -> None:
    assert compute_technicals([{"date": "2026-11-30", "open": 10, "high": 11, "low": 9, "close": 10, "volume": 100}]) is None
