"""Deterministic technical indicators calculator (SMA, EMA, MACD, RSI, ATR, BB, Volume Ratio)."""

from __future__ import annotations

import math
from typing import Any

from tw_stock_agent.models import TechnicalSnapshot


def _sma(values: list[float], period: int) -> float | None:
    if len(values) < period:
        return None
    return sum(values[-period:]) / period


def _ema_series(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    emas = [values[0]]
    for price in values[1:]:
        emas.append(price * k + emas[-1] * (1.0 - k))
    return emas


def _rsi_wilder(closes: list[float], period: int = 14) -> float | None:
    if len(closes) <= period:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    gains = [max(d, 0.0) for d in deltas[:period]]
    losses = [max(-d, 0.0) for d in deltas[:period]]
    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period
    for d in deltas[period:]:
        gain = max(d, 0.0)
        loss = max(-d, 0.0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
    if avg_loss == 0:
        return 100.0 if avg_gain > 0 else 50.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(bars: list[dict[str, Any]], period: int = 14) -> float | None:
    if len(bars) <= period:
        return None
    trs: list[float] = []
    for i in range(1, len(bars)):
        h = float(bars[i]["high"])
        l = float(bars[i]["low"])
        prev_c = float(bars[i - 1]["close"])
        tr = max(h - l, abs(h - prev_c), abs(l - prev_c))
        trs.append(tr)
    if len(trs) < period:
        return None
    atr_val = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr_val = (atr_val * (period - 1) + tr) / period
    return atr_val


def compute_technicals(bars: list[dict[str, Any]]) -> TechnicalSnapshot | None:
    if not bars or len(bars) < 5:
        return None
    closes = [float(b["close"]) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    volumes = [float(b.get("volume", 0)) for b in bars]

    latest_close = closes[-1]
    latest_date = str(bars[-1]["date"])

    sma5 = _sma(closes, 5)
    sma10 = _sma(closes, 10)
    sma20 = _sma(closes, 20)
    sma60 = _sma(closes, 60)
    rsi14 = _rsi_wilder(closes, 14)
    atr14 = _atr(bars, 14)

    macd_val = macd_sig = macd_hist = None
    if len(closes) >= 35:
        ema12 = _ema_series(closes, 12)
        ema26 = _ema_series(closes, 26)
        macd_series = [a - b for a, b in zip(ema12, ema26)]
        sig_series = _ema_series(macd_series, 9)
        macd_val = macd_series[-1]
        macd_sig = sig_series[-1]
        macd_hist = macd_val - macd_sig

    bb_upper = bb_lower = None
    if sma20 is not None and len(closes) >= 20:
        win = closes[-20:]
        var = sum((x - sma20) ** 2 for x in win) / 20.0
        std = math.sqrt(var)
        bb_upper = sma20 + 2.0 * std
        bb_lower = sma20 - 2.0 * std

    vol_ratio_20d = None
    if len(volumes) >= 21:
        avg_vol = sum(volumes[-21:-1]) / 20.0
        if avg_vol > 0:
            vol_ratio_20d = volumes[-1] / avg_vol

    ma20_bias = ((latest_close - sma20) / sma20 * 100.0) if sma20 else None
    ma60_bias = ((latest_close - sma60) / sma60 * 100.0) if sma60 else None

    high_20d = max(highs[-20:]) if len(highs) >= 20 else max(highs)
    low_20d = min(lows[-20:]) if len(lows) >= 20 else min(lows)
    high_60d = max(highs[-60:]) if len(highs) >= 60 else max(highs)
    low_60d = min(lows[-60:]) if len(lows) >= 60 else min(lows)

    trend_label = _classify_trend(
        close=latest_close,
        sma5=sma5,
        sma20=sma20,
        sma60=sma60,
        rsi14=rsi14,
        ma20_bias=ma20_bias,
    )

    return TechnicalSnapshot(
        date=latest_date,
        close=round(latest_close, 2),
        sma5=round(sma5, 2) if sma5 is not None else None,
        sma10=round(sma10, 2) if sma10 is not None else None,
        sma20=round(sma20, 2) if sma20 is not None else None,
        sma60=round(sma60, 2) if sma60 is not None else None,
        rsi14=round(rsi14, 1) if rsi14 is not None else None,
        macd=round(macd_val, 2) if macd_val is not None else None,
        macd_signal=round(macd_sig, 2) if macd_sig is not None else None,
        macd_hist=round(macd_hist, 2) if macd_hist is not None else None,
        atr14=round(atr14, 2) if atr14 is not None else None,
        bb_upper=round(bb_upper, 2) if bb_upper is not None else None,
        bb_lower=round(bb_lower, 2) if bb_lower is not None else None,
        volume_ratio_20d=round(vol_ratio_20d, 2) if vol_ratio_20d is not None else None,
        ma20_bias_pct=round(ma20_bias, 2) if ma20_bias is not None else None,
        ma60_bias_pct=round(ma60_bias, 2) if ma60_bias is not None else None,
        high_20d=round(high_20d, 2),
        low_20d=round(low_20d, 2),
        high_60d=round(high_60d, 2),
        low_60d=round(low_60d, 2),
        trend_label=trend_label,
    )


def _classify_trend(
    close: float,
    sma5: float | None,
    sma20: float | None,
    sma60: float | None,
    rsi14: float | None,
    ma20_bias: float | None,
) -> str:
    if rsi14 is not None and rsi14 >= 75 and (ma20_bias or 0) >= 12:
        return "高檔過熱（正乖離偏大）"
    if sma5 and sma20 and sma60 and close > sma5 > sma20 > sma60:
        return "強勢多頭排列"
    if sma20 and sma60 and close > sma20 and close > sma60:
        return "偏多格局（站穩月季線）"
    if sma20 and sma60 and close < sma20 and close < sma60:
        return "弱勢空方（跌破月季線）"
    if sma20 and close < sma20:
        return "轉弱測試支撐（跌破月線）"
    return "區間震盪整理"
