"""Typed data structures shared across collectors, analyzers, LLMs, and formatters."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class MarketQuote:
    code: str
    name: str
    market: str  # "TWSE" | "TPEX" | "US"
    date: str  # ISO YYYY-MM-DD
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    change: float | None = None
    change_pct: float | None = None
    volume_shares: int | None = None
    trade_value_twd: float | None = None
    pe_ratio: float | None = None
    pb_ratio: float | None = None
    dividend_yield: float | None = None
    revenue_yoy_pct: float | None = None
    revenue_mom_pct: float | None = None
    revenue_month: str | None = None
    foreign_net_lots: float | None = None
    trust_net_lots: float | None = None
    dealer_net_lots: float | None = None
    total_inst_net_lots: float | None = None
    margin_balance_lots: int | None = None
    margin_net_change_lots: int | None = None
    short_balance_lots: int | None = None
    currency: str = "TWD"


@dataclass
class TechnicalSnapshot:
    date: str
    close: float
    sma5: float | None = None
    sma10: float | None = None
    sma20: float | None = None
    sma60: float | None = None
    rsi14: float | None = None
    macd: float | None = None
    macd_signal: float | None = None
    macd_hist: float | None = None
    atr14: float | None = None
    bb_upper: float | None = None
    bb_lower: float | None = None
    volume_ratio_20d: float | None = None
    ma20_bias_pct: float | None = None
    ma60_bias_pct: float | None = None
    high_20d: float | None = None
    low_20d: float | None = None
    high_60d: float | None = None
    low_60d: float | None = None
    trend_label: str = "震盪整理"


@dataclass
class NewsItem:
    title: str
    source: str
    published: str
    url: str = ""
    category: str = "news"  # "news" | "mops"


@dataclass
class MacroSnapshot:
    as_of_date: str
    taiex_close: float | None = None
    taiex_change_pct: float | None = None
    tpex_close: float | None = None
    tpex_change_pct: float | None = None
    sox_change_pct: float | None = None
    nasdaq_change_pct: float | None = None
    sp500_change_pct: float | None = None
    tsm_adr_price: float | None = None
    tsm_adr_change_pct: float | None = None
    usd_twd: float | None = None
    vix_close: float | None = None
    foreign_market_net_bil: float | None = None
    trust_market_net_bil: float | None = None
    dealer_market_net_bil: float | None = None
    total_inst_market_net_bil: float | None = None
    market_regime: str = "中性觀望"
    suggested_exposure: str = "50%–65%"
    headlines: list[NewsItem] = field(default_factory=list)
    taiex_history: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class HoldingPosition:
    code: str
    name: str
    shares: float
    avg_cost: float | None = None
    thesis: str = ""
    target_price: float | None = None
    custom_stop_loss: float | None = None
    market: str = "AUTO"  # "AUTO" | "TWSE" | "TPEX" | "US"
    dividends_received: float = 0.0


@dataclass
class HoldingVerdict:
    position: HoldingPosition
    quote: MarketQuote | None
    technicals: TechnicalSnapshot | None
    news: list[NewsItem]
    action: str  # "建議賣出" | "分批減碼" | "觀察警戒" | "續抱"
    urgency: str  # "高" | "中" | "低"
    unrealized_pnl_pct: float | None
    unrealized_pnl_twd: float | None
    defense_price: float | None
    sell_reasons: list[str]
    sell_benefits: list[str]
    hold_reasons: list[str]
    key_points: list[str]
    position_value_twd: float | None = None
    currency: str = "TWD"
    total_return_with_div_pct: float | None = None
    price_history: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class CandidatePick:
    quote: MarketQuote
    technicals: TechnicalSnapshot | None
    news: list[NewsItem]
    total_score: float
    score_breakdown: dict[str, float]
    why_buy: list[str]
    key_points: list[str]
    risks: list[str]
    watch_entry_zone: str
    invalidation_level: float | None
    price_history: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class AnalysisBundle:
    generated_at: str
    market_date: str
    mode: str  # "post_market" | "pre_market"
    macro: MacroSnapshot
    holdings: list[HoldingVerdict]
    candidates: list[CandidatePick]
    watchlist_summary: list[MarketQuote]
    data_warnings: list[str] = field(default_factory=list)


@dataclass
class DailyBrief:
    generated_at: str
    market_date: str
    llm_provider_used: str
    market_headline: str
    market_summary: str
    action_plan_today: str
    holdings_briefs: list[dict[str, Any]]
    buy_picks: list[dict[str, Any]]
    catalysts_and_risks: list[str]
    disclaimer: str
    bundle: AnalysisBundle
