"""Tests for multi-factor stock candidate screener."""

from tw_stock_agent.analysis.screener import score_candidate
from tw_stock_agent.models import MarketQuote, NewsItem, TechnicalSnapshot


def test_strong_candidate_outranks_weak_candidate() -> None:
    strong_q = MarketQuote(
        "2454", "聯發科", "TWSE", "2026-11-30",
        close=1335.0, change_pct=2.3, trade_value_twd=10_000_000_000,
        pe_ratio=19.5, dividend_yield=4.2, revenue_yoy_pct=26.0, revenue_mom_pct=8.0,
        foreign_net_lots=2200, trust_net_lots=450, total_inst_net_lots=2700, margin_net_change_lots=-120,
    )
    strong_t = TechnicalSnapshot(
        "2026-11-30", close=1335.0, sma5=1305.0, sma10=1290.0, sma20=1270.0, sma60=1210.0,
        rsi14=61.0, macd=14.0, macd_signal=10.0, macd_hist=4.0, atr14=25.0, volume_ratio_20d=1.4, ma20_bias_pct=5.1,
    )
    weak_q = MarketQuote(
        "9999", "弱勢股", "TPEX", "2026-11-30",
        close=45.0, change_pct=-3.1, trade_value_twd=80_000_000,
        pe_ratio=80.0, revenue_yoy_pct=-18.0, revenue_mom_pct=-5.0,
        foreign_net_lots=-1200, trust_net_lots=-300, total_inst_net_lots=-1500, margin_net_change_lots=3200,
    )
    weak_t = TechnicalSnapshot(
        "2026-11-30", close=45.0, sma5=46.5, sma20=48.0, sma60=50.0,
        rsi14=34.0, macd=-1.2, macd_signal=-0.4, macd_hist=-0.8, atr14=1.5, ma20_bias_pct=-6.2,
    )

    strong_pick = score_candidate(
        strong_q, strong_t, [NewsItem("出貨優於預期", "新聞", "2026-11-30")], is_watchlist=True
    )
    weak_pick = score_candidate(weak_q, weak_t, [], is_watchlist=False)

    assert strong_pick.total_score > weak_pick.total_score + 40
    assert strong_pick.invalidation_level is not None and strong_pick.invalidation_level < 1335.0
    assert len(strong_pick.why_buy) >= 2
