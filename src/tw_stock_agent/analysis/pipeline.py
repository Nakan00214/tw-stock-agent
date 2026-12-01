"""End-to-end Taiwan stock data aggregation and deterministic scoring pipeline."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

from tw_stock_agent.analysis.holdings_advisor import evaluate_holding
from tw_stock_agent.analysis.indicators import compute_technicals
from tw_stock_agent.analysis.screener import score_candidate
from tw_stock_agent.collectors.macro_and_history import MacroAndHistoryCollector
from tw_stock_agent.collectors.news import NewsCollector
from tw_stock_agent.collectors.tpex import TpexCollector
from tw_stock_agent.collectors.twse import TwseCollector
from tw_stock_agent.config import AppConfig
from tw_stock_agent.models import (
    AnalysisBundle,
    HoldingPosition,
    HoldingVerdict,
    MacroSnapshot,
    MarketQuote,
    NewsItem,
    TechnicalSnapshot,
)
from tw_stock_agent.utils.http import HttpClient
from tw_stock_agent.utils.parsing import is_common_stock_code, is_us_symbol, now_taipei


def _merge_quote_fields(
    quotes: dict[str, MarketQuote],
    valuations: dict[str, dict[str, float | None]],
    revenues: dict[str, dict[str, Any]],
    inst_flows: dict[str, dict[str, float | None]],
    margins: dict[str, dict[str, int | None]],
) -> None:
    for code, q in quotes.items():
        if code in valuations:
            val = valuations[code]
            q.pe_ratio = val.get("pe_ratio")
            q.dividend_yield = val.get("dividend_yield")
            q.pb_ratio = val.get("pb_ratio")
        if code in revenues:
            rev = revenues[code]
            q.revenue_month = rev.get("revenue_month")
            q.revenue_mom_pct = rev.get("revenue_mom_pct")
            q.revenue_yoy_pct = rev.get("revenue_yoy_pct")
        if code in inst_flows:
            inst = inst_flows[code]
            q.foreign_net_lots = inst.get("foreign_net_lots")
            q.trust_net_lots = inst.get("trust_net_lots")
            q.dealer_net_lots = inst.get("dealer_net_lots")
            q.total_inst_net_lots = inst.get("total_inst_net_lots")
        if code in margins:
            m = margins[code]
            q.margin_balance_lots = m.get("margin_balance_lots")
            q.margin_net_change_lots = m.get("margin_net_change_lots")
            q.short_balance_lots = m.get("short_balance_lots")


def run_data_pipeline(
    cfg: AppConfig,
    mode: str = "post_market",
    finmind_token: str = "",
) -> AnalysisBundle:
    http = HttpClient(timeout_sec=cfg.request_timeout_sec)
    twse = TwseCollector(http)
    tpex = TpexCollector(http)
    macro_col = MacroAndHistoryCollector(http, finmind_token=finmind_token)
    news_col = NewsCollector(http)

    warnings: list[str] = []
    quotes: dict[str, MarketQuote] = {}

    # 1. Fetch TWSE market data
    twse_quotes: dict[str, MarketQuote] = {}
    twse_val: dict[str, dict[str, float | None]] = {}
    twse_rev: dict[str, dict[str, Any]] = {}
    twse_margin: dict[str, dict[str, int | None]] = {}
    twse_inst: dict[str, dict[str, float | None]] = {}
    mops_news: dict[str, list[NewsItem]] = {}
    inst_summary: dict[str, float | None] = {}

    try:
        twse_quotes = twse.fetch_daily_quotes()
    except Exception as exc:
        warnings.append(f"TWSE 收盤行情抓取失敗: {exc}")
    try:
        twse_val = twse.fetch_valuations()
    except Exception as exc:
        warnings.append(f"TWSE 估值資料抓取失敗: {exc}")
    try:
        twse_rev = twse.fetch_monthly_revenue()
    except Exception as exc:
        warnings.append(f"TWSE 月營收抓取失敗: {exc}")
    try:
        twse_margin = twse.fetch_margin_balances()
    except Exception as exc:
        warnings.append(f"TWSE 融資融券抓取失敗: {exc}")
    try:
        mops_news = twse.fetch_material_disclosures()
    except Exception as exc:
        warnings.append(f"TWSE 重大訊息抓取失敗: {exc}")

    # Determine latest TWSE date for T86 & BFI82U
    latest_twse_date = next(iter(twse_quotes.values())).date if twse_quotes else None
    try:
        _, twse_inst = twse.fetch_institutional_by_stock(target_date=latest_twse_date)
    except Exception as exc:
        warnings.append(f"TWSE 三大法人明細抓取失敗: {exc}")
    try:
        inst_summary = twse.fetch_market_institutional_summary(target_date=latest_twse_date)
    except Exception as exc:
        warnings.append(f"TWSE 三大法人買賣金額彙總抓取失敗: {exc}")

    _merge_quote_fields(twse_quotes, twse_val, twse_rev, twse_inst, twse_margin)
    quotes.update(twse_quotes)

    # 2. Fetch TPEx (OTC) market data (short-circuit if TPEx host is unreachable/timing out)
    tpex_quotes: dict[str, MarketQuote] = {}
    tpex_val: dict[str, dict[str, float | None]] = {}
    tpex_rev: dict[str, dict[str, Any]] = {}
    tpex_inst: dict[str, dict[str, float | None]] = {}
    tpex_margin: dict[str, dict[str, int | None]] = {}
    tpex_ok = False
    try:
        tpex_quotes = tpex.fetch_daily_quotes()
        tpex_ok = bool(tpex_quotes)
    except Exception as exc:
        warnings.append(f"TPEx 上櫃行情暫時無法連線（已快速略過，不影響上市與美股分析）: {type(exc).__name__}")

    if tpex_ok:
        try:
            tpex_val = tpex.fetch_valuations()
        except Exception as exc:
            warnings.append(f"TPEx 估值資料抓取失敗: {exc}")
        try:
            tpex_rev = tpex.fetch_monthly_revenue()
        except Exception as exc:
            warnings.append(f"TPEx 月營收抓取失敗: {exc}")
        try:
            tpex_inst = tpex.fetch_institutional_by_stock()
        except Exception as exc:
            warnings.append(f"TPEx 三大法人抓取失敗: {exc}")
        try:
            tpex_margin = tpex.fetch_margin_balances()
        except Exception as exc:
            warnings.append(f"TPEx 融資融券抓取失敗: {exc}")

    _merge_quote_fields(tpex_quotes, tpex_val, tpex_rev, tpex_inst, tpex_margin)
    for code, q in tpex_quotes.items():
        if code not in quotes:
            quotes[code] = q

    # 3. Macro snapshot + market headlines
    macro = macro_col.fetch_macro_snapshot(inst_summary=inst_summary)
    if macro.tpex_close is None:
        try:
            tpex_c, tpex_pct = tpex.fetch_tpex_index()
            macro.tpex_close = tpex_c
            macro.tpex_change_pct = tpex_pct
        except Exception:
            pass
    max_mkt_news = int(cfg.settings.get("report", {}).get("max_market_news", 5))
    macro.headlines = news_col.fetch_market_headlines(limit=max_mkt_news)

    market_date = max([d for d in (latest_twse_date, macro.as_of_date) if d], default=now_taipei().strftime("%Y-%m-%d"))

    # 4. Build target symbol set (holdings + watchlist + scan_universe + top institutional buyers)
    ds_cfg = cfg.settings.get("data_sources", {})
    universe_mode = ds_cfg.get("universe_mode", "curated_plus_institutional")
    min_turnover = float(ds_cfg.get("min_daily_turnover_twd", 100_000_000))
    min_price = float(ds_cfg.get("min_price_twd", 15.0))
    top_inst_limit = int(ds_cfg.get("top_institutional_scan_limit", 12))

    # Pre-fetch US holdings (e.g. QQQ) directly via Yahoo Finance
    tech_map: dict[str, TechnicalSnapshot | None] = {}
    bars_map: dict[str, list[dict[str, Any]]] = {}
    us_holding_codes: set[str] = set()
    for pos in cfg.holdings:
        if pos.market == "US" or (pos.code not in quotes and is_us_symbol(pos.code)):
            us_holding_codes.add(pos.code)
            us_q, us_bars = macro_col.fetch_us_quote_and_history(pos.code, fallback_name=pos.name)
            if us_q:
                quotes[pos.code] = us_q
            if us_bars:
                bars_map[pos.code] = us_bars[-45:]
                tech_map[pos.code] = compute_technicals(us_bars)

    holding_codes = [h.code for h in cfg.holdings]
    watchlist_set = set(cfg.watchlist)
    candidate_pool: list[str] = []
    seen_codes: set[str] = set()

    def add_code(c: str) -> None:
        if c and c not in seen_codes:
            seen_codes.add(c)
            candidate_pool.append(c)

    for c in holding_codes:
        if c not in us_holding_codes:
            add_code(c)
    for c in cfg.watchlist:
        add_code(c)
    if universe_mode != "watchlist_only":
        for c in cfg.scan_universe:
            add_code(c)
        # Add top institutional net-buy common stocks across TWSE + TPEx
        inst_ranked = [
            q
            for q in quotes.values()
            if is_common_stock_code(q.code)
            and (q.close or 0) >= min_price
            and (q.trade_value_twd or 0) >= min_turnover
            and (q.total_inst_net_lots or 0) > 0
        ]
        inst_ranked.sort(key=lambda x: x.total_inst_net_lots or 0.0, reverse=True)
        for q in inst_ranked[:top_inst_limit]:
            add_code(q.code)

    # 5. Fetch 6-month OHLCV history concurrently for TW stocks/ETFs
    def _fetch_tech(code: str) -> tuple[str, TechnicalSnapshot | None, list[dict[str, Any]]]:
        mkt = quotes[code].market if code in quotes else "TWSE"
        bars = macro_col.fetch_stock_history(code, market=mkt)
        return code, compute_technicals(bars), bars

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(_fetch_tech, code) for code in candidate_pool if code not in tech_map]
        for fut in as_completed(futures):
            try:
                code, snap, bars = fut.result()
                tech_map[code] = snap
                if bars:
                    bars_map[code] = bars[-45:]
                if len(bars) >= 2 and code in quotes and bars[-1]["date"] > quotes[code].date:
                    q_obj = quotes[code]
                    c_new = float(bars[-1]["close"])
                    c_prev = float(bars[-2]["close"])
                    q_obj.date = bars[-1]["date"]
                    q_obj.close = round(c_new, 2)
                    q_obj.change = round(c_new - c_prev, 2)
                    q_obj.change_pct = round(((c_new - c_prev) / c_prev) * 100.0, 2) if c_prev > 0 else q_obj.change_pct
            except Exception:
                continue

    # 6. Evaluate Holdings (with institutional streak & news)
    strat_cfg = cfg.settings.get("strategy", {})
    holding_rules = strat_cfg.get("holdings_rules", {})
    max_stock_news = int(cfg.settings.get("report", {}).get("max_news_per_stock", 3))

    holding_verdicts: list[HoldingVerdict] = []
    for pos in cfg.holdings:
        q = quotes.get(pos.code)
        if q and pos.name == pos.code and q.name:
            pos.name = q.name
        tech = tech_map.get(pos.code)
        is_us = pos.code in us_holding_codes or (q is not None and q.market == "US")
        streak = {} if is_us else macro_col.fetch_institutional_streak(pos.code)
        stock_news = news_col.fetch_stock_catalysts(
            pos.code,
            q.name if q else pos.name,
            mops_news,
            limit=max_stock_news,
            market="US" if is_us else (q.market if q else "TWSE"),
        )
        verdict = evaluate_holding(
            position=pos,
            quote=q,
            tech=tech,
            news=stock_news,
            rules=holding_rules,
            inst_streak=streak,
            usd_twd=macro.usd_twd,
        )
        verdict.price_history = bars_map.get(pos.code, [])
        holding_verdicts.append(verdict)

    # 7. Score Buy Candidates (excluding stocks already in holdings unless user wants add-on, better exclude holdings from "new buy")
    holding_code_set = set(holding_codes)
    weights = strat_cfg.get("scoring_weights", {})
    scored_candidates = []
    for code in candidate_pool:
        if code in holding_code_set:
            continue
        q = quotes.get(code)
        if not q or q.close is None:
            continue
        if q.close < min_price:
            continue
        if (q.trade_value_twd or 0) < min_turnover and code not in watchlist_set:
            continue
        scored_candidates.append(
            score_candidate(
                quote=q,
                tech=tech_map.get(code),
                news=[],  # enrich top picks right after sorting to save RSS calls
                is_watchlist=code in watchlist_set,
                weights=weights,
            )
        )

    scored_candidates.sort(key=lambda c: c.total_score, reverse=True)
    max_buys = int(cfg.settings.get("report", {}).get("max_buy_candidates", 3))
    top_picks = scored_candidates[:max_buys]

    # Enrich top picks with institutional streak + news
    for pick in top_picks:
        code = pick.quote.code
        streak = macro_col.fetch_institutional_streak(code)
        stock_news = news_col.fetch_stock_catalysts(code, pick.quote.name, mops_news, limit=max_stock_news)
        enriched = score_candidate(
            quote=pick.quote,
            tech=pick.technicals,
            news=stock_news,
            is_watchlist=code in watchlist_set,
            weights=weights,
            inst_streak=streak,
        )
        pick.total_score = enriched.total_score
        pick.score_breakdown = enriched.score_breakdown
        pick.why_buy = enriched.why_buy
        pick.key_points = enriched.key_points
        pick.risks = enriched.risks
        pick.news = stock_news
        pick.price_history = bars_map.get(code, [])

    top_picks.sort(key=lambda c: c.total_score, reverse=True)

    watchlist_summary = [quotes[c] for c in cfg.watchlist if c in quotes]

    return AnalysisBundle(
        generated_at=now_taipei().strftime("%Y-%m-%d %H:%M TST"),
        market_date=market_date,
        mode=mode,
        macro=macro,
        holdings=holding_verdicts,
        candidates=top_picks,
        watchlist_summary=watchlist_summary,
        data_warnings=warnings,
    )


def _demo_bars(start_close: float, end_close: float, count: int = 35) -> list[dict[str, Any]]:
    import datetime as dt
    import math

    end_d = dt.date(2026, 11, 30)
    out: list[dict[str, Any]] = []
    for i in range(count):
        ratio = i / max(1, count - 1)
        wiggle = math.sin(i * 0.55) * (abs(end_close - start_close) * 0.14 + end_close * 0.008)
        c = round(start_close + (end_close - start_close) * ratio + (wiggle if i < count - 1 else 0.0), 2)
        prev_c = out[-1]["close"] if out else round(c * 0.995, 2)
        o = round((prev_c + c) / 2.0, 2)
        spread = abs(c - o) + c * 0.009
        out.append(
            {
                "date": (end_d - dt.timedelta(days=count - 1 - i)).isoformat(),
                "open": o,
                "high": round(max(o, c) + spread * 0.55, 2),
                "low": round(min(o, c) - spread * 0.55, 2),
                "close": c,
                "volume": int(18_000_000 * (0.85 + 0.35 * ((i * 7) % 5) / 4.0)),
            }
        )
    return out


def build_demo_bundle() -> AnalysisBundle:
    """Offline realistic demo dataset for testing WhatsApp/HTML/LLM without network."""
    macro = MacroSnapshot(
        as_of_date="2026-11-30",
        taiex_close=23450.5,
        taiex_change_pct=0.85,
        tpex_close=262.4,
        tpex_change_pct=0.42,
        sox_change_pct=1.65,
        nasdaq_change_pct=1.12,
        sp500_change_pct=0.74,
        tsm_adr_price=196.8,
        tsm_adr_change_pct=2.15,
        usd_twd=32.35,
        vix_close=15.4,
        foreign_market_net_bil=142.6,
        trust_market_net_bil=38.4,
        dealer_market_net_bil=12.1,
        total_inst_market_net_bil=193.1,
        market_regime="偏多攻擊（量價與籌碼順風）",
        suggested_exposure="65%–80%（順勢分批操作，嚴守移動停利）",
        headlines=[
            NewsItem("費半指數勁揚 1.65%，台積電 ADR 溢價擴大領漲半導體族群", "示範新聞", "2026-11-30"),
            NewsItem("三大法人合計買超台股 193 億元，外資終止連賣轉站買方", "示範新聞", "2026-11-30"),
        ],
        taiex_history=_demo_bars(22650.0, 23450.5),
    )

    h1_pos = HoldingPosition("2330", "台積電", 1000, 980.0, "AI 先進製程", 1200.0, 910.0)
    h1_q = MarketQuote(
        "2330", "台積電", "TWSE", "2026-11-30",
        1045.0, 1060.0, 1040.0, 1055.0, 15.0, 1.44,
        35_000_000, 36_800_000_000, 24.5, 6.2, 1.52,
        29.4, 8.2, "2026-10", 6200.0, 850.0, 310.0, 7360.0, 18500, -320, 420,
    )
    h1_t = TechnicalSnapshot(
        "2026-11-30", 1055.0, 1038.0, 1026.0, 1012.0, 975.0, 63.5,
        12.4, 9.8, 2.6, 22.0, 1068.0, 956.0, 1.28, 4.25, 8.21, 1065.0, 990.0, 1065.0, 935.0,
        "強勢多頭排列",
    )
    h1 = evaluate_holding(
        h1_pos, h1_q, h1_t,
        [NewsItem("先進封裝產能滿載，法人上調明年資本支出預期", "示範新聞", "2026-11-30")],
        {},
        {"foreign_streak_days": 3, "trust_streak_days": 5},
    )
    h1.price_history = _demo_bars(965.0, 1055.0)

    h2_pos = HoldingPosition("2317", "鴻海", 2000, 215.0, "AI 伺服器組裝")
    h2_q = MarketQuote(
        "2317", "鴻海", "TWSE", "2026-11-30",
        198.0, 199.5, 193.5, 194.5, -4.5, -2.26,
        62_000_000, 12_100_000_000, 16.8, 1.7, 2.78,
        12.3, -4.1, "2026-10", -8400.0, -450.0, -600.0, -9450.0, 74200, 1850, 2300,
    )
    h2_t = TechnicalSnapshot(
        "2026-11-30", 194.5, 199.0, 202.0, 204.5, 196.0, 38.2,
        -2.4, -1.1, -1.3, 5.1, 214.0, 193.0, 1.45, -4.89, -0.77, 212.0, 193.5, 218.0, 186.0,
        "弱勢空方（跌破月季線）",
    )
    h2 = evaluate_holding(
        h2_pos, h2_q, h2_t,
        [NewsItem("短線外資調節電子代工權值股，留意季線攻防", "示範新聞", "2026-11-30")],
        {},
        {"foreign_streak_days": -4, "trust_streak_days": -1},
    )
    h2.price_history = _demo_bars(216.0, 194.5)

    c1_q = MarketQuote(
        "2454", "聯發科", "TWSE", "2026-11-30",
        1310.0, 1340.0, 1305.0, 1335.0, 30.0, 2.30,
        9_500_000, 12_600_000_000, 20.4, 5.1, 3.85,
        24.6, 11.2, "2026-10", 2150.0, 420.0, 120.0, 2690.0, 6200, -150, 180,
    )
    c1_t = TechnicalSnapshot(
        "2026-11-30", 1335.0, 1302.0, 1285.0, 1268.0, 1220.0, 61.8,
        15.2, 10.6, 4.6, 28.5, 1345.0, 1191.0, 1.38, 5.28, 9.43, 1340.0, 1215.0, 1340.0, 1150.0,
        "強勢多頭排列",
    )
    c1 = score_candidate(
        c1_q, c1_t,
        [NewsItem("旗艦手機晶片出貨優於預期，外資調升評等", "示範新聞", "2026-11-30")],
        is_watchlist=True,
        inst_streak={"foreign_streak_days": 4, "trust_streak_days": 3},
    )
    c1.price_history = _demo_bars(1210.0, 1335.0)

    c2_q = MarketQuote(
        "2891", "中信金", "TWSE", "2026-11-30",
        38.1, 38.6, 38.0, 38.5, 0.45, 1.18,
        48_000_000, 1_840_000_000, 11.8, 1.6, 4.68,
        18.2, 5.4, "2026-10", 9800.0, 1200.0, 350.0, 11350.0, 15200, -400, 900,
    )
    c2_t = TechnicalSnapshot(
        "2026-11-30", 38.5, 37.9, 37.6, 37.2, 36.1, 59.4,
        0.38, 0.25, 0.13, 0.65, 38.8, 35.6, 1.22, 3.49, 6.65, 38.6, 36.2, 38.6, 34.8,
        "強勢多頭排列",
    )
    c2 = score_candidate(
        c2_q, c2_t,
        [NewsItem("前十月獲利創同期新高，法人逢低佈局金融股", "示範新聞", "2026-11-30")],
        is_watchlist=True,
        inst_streak={"foreign_streak_days": 5, "trust_streak_days": 2},
    )
    c2.price_history = _demo_bars(35.8, 38.5)

    return AnalysisBundle(
        generated_at="2026-11-30 15:20 TST",
        market_date="2026-11-30",
        mode="post_market",
        macro=macro,
        holdings=[h1, h2],
        candidates=[c1, c2],
        watchlist_summary=[c1_q, c2_q],
        data_warnings=[],
    )
