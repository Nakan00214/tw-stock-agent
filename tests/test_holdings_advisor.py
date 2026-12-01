"""Tests for holdings sell/trim/hold evaluation and sell-benefits generation."""

from tw_stock_agent.analysis.holdings_advisor import evaluate_holding
from tw_stock_agent.models import HoldingPosition, MarketQuote, TechnicalSnapshot


def test_holding_broken_trend_triggers_sell_with_benefits() -> None:
    pos = HoldingPosition("2317", "鴻海", 2000, 220.0)
    quote = MarketQuote(
        "2317", "鴻海", "TWSE", "2026-11-30",
        close=195.0, change_pct=-2.5, foreign_net_lots=-5000, trust_net_lots=-300, total_inst_net_lots=-5500,
    )
    tech = TechnicalSnapshot(
        "2026-11-30", close=195.0, sma5=200.0, sma20=206.0, sma60=201.0,
        rsi14=36.0, macd=-2.1, macd_signal=-0.8, macd_hist=-1.3, atr14=4.5, volume_ratio_20d=1.5,
    )
    verdict = evaluate_holding(pos, quote, tech, news=[], rules={})
    assert verdict.action == "建議賣出"
    assert verdict.urgency == "高"
    assert len(verdict.sell_reasons) >= 2
    assert any("釋放" in b or "截斷" in b for b in verdict.sell_benefits)


def test_holding_overheated_profit_triggers_trim() -> None:
    pos = HoldingPosition("2330", "台積電", 1000, 800.0, target_price=1050.0)
    quote = MarketQuote(
        "2330", "台積電", "TWSE", "2026-11-30",
        close=1060.0, change_pct=3.0, foreign_net_lots=-2000, trust_net_lots=100, total_inst_net_lots=-1800,
    )
    tech = TechnicalSnapshot(
        "2026-11-30", close=1060.0, sma5=1020.0, sma20=920.0, sma60=880.0,
        rsi14=78.0, ma20_bias_pct=15.2, atr14=20.0,
    )
    verdict = evaluate_holding(pos, quote, tech, news=[], rules={})
    assert verdict.action == "分批減碼"
    assert verdict.unrealized_pnl_pct is not None and verdict.unrealized_pnl_pct > 25.0
    assert any("鎖定既得獲利" in b for b in verdict.sell_benefits)


def test_holding_healthy_uptrend_holds_with_defense() -> None:
    pos = HoldingPosition("2891", "中信金", 3000, 35.0)
    quote = MarketQuote(
        "2891", "中信金", "TWSE", "2026-11-30",
        close=38.0, change_pct=1.1, foreign_net_lots=2500, trust_net_lots=500, total_inst_net_lots=3000,
        revenue_yoy_pct=18.0, pe_ratio=11.5, dividend_yield=4.7,
    )
    tech = TechnicalSnapshot(
        "2026-11-30", close=38.0, sma5=37.5, sma20=36.8, sma60=35.4,
        rsi14=58.0, ma20_bias_pct=3.2, atr14=0.6,
    )
    verdict = evaluate_holding(pos, quote, tech, news=[], rules={})
    assert verdict.action == "續抱"
    assert verdict.defense_price is not None and verdict.defense_price < 38.0
    assert len(verdict.sell_benefits) >= 1


def test_fractional_us_etf_without_cost_evaluates_cleanly() -> None:
    pos = HoldingPosition("QQQ", "Invesco QQQ Trust", 1.94466, avg_cost=None, market="US")
    quote = MarketQuote(
        "QQQ", "Invesco QQQ Trust", "US", "2026-11-30", currency="USD", close=658.15, change_pct=1.1
    )
    tech = TechnicalSnapshot(
        "2026-11-30", close=658.15, sma5=650.0, sma20=640.0, sma60=620.0, rsi14=60.0, atr14=8.0
    )
    verdict = evaluate_holding(pos, quote, tech, news=[], rules={}, usd_twd=32.5)
    assert verdict.action == "續抱"
    assert verdict.currency == "USD"
    assert verdict.unrealized_pnl_pct is None
    assert verdict.position_value_twd is not None and verdict.position_value_twd > 40000
    assert any("1.94466 股" in p and "US$" in p for p in verdict.key_points)


def test_tw_etf_dividends_and_odd_lot_reminder() -> None:
    pos = HoldingPosition("00991A", "主動復華未來50", 603, avg_cost=13.63, market="TWSE", dividends_received=187.0)
    quote = MarketQuote("00991A", "主動復華未來50", "TWSE", "2026-12-01", close=13.54, change_pct=2.19)
    tech = TechnicalSnapshot("2026-12-01", close=13.54, sma5=13.1, sma20=13.0, sma60=14.0, rsi14=52.0, atr14=0.35)
    verdict = evaluate_holding(pos, quote, tech, news=[], rules={})
    assert verdict.total_return_with_div_pct is not None and verdict.total_return_with_div_pct > 1.0
    assert any("含息報酬" in p for p in verdict.key_points)
    assert any("盤中零股 09:00–13:30" in p for p in verdict.key_points)
