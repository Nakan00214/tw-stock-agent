"""Multi-factor Taiwan stock buy candidate screener (Trend + Institutional Chips + Fundamentals + Catalysts)."""

from __future__ import annotations

from typing import Any

from tw_stock_agent.models import CandidatePick, MarketQuote, NewsItem, TechnicalSnapshot
from tw_stock_agent.utils.parsing import fmt_num, fmt_signed


def score_candidate(
    quote: MarketQuote,
    tech: TechnicalSnapshot | None,
    news: list[NewsItem],
    is_watchlist: bool,
    weights: dict[str, Any] | None = None,
    inst_streak: dict[str, Any] | None = None,
) -> CandidatePick:
    w = weights or {}
    max_trend = float(w.get("trend_momentum", 30))
    max_chips = float(w.get("institutional_chips", 30))
    max_fund = float(w.get("fundamentals_valuation", 25))
    max_cat = float(w.get("catalysts_risk", 15))

    why_buy: list[str] = []
    key_points: list[str] = []
    risks: list[str] = []

    # 1. Trend & Momentum (raw max 30, scaled to max_trend)
    t_raw = 0.0
    if tech is not None:
        if tech.sma20 and tech.close > tech.sma20:
            t_raw += 8.0
            why_buy.append(f"股價站上月線 ({fmt_num(tech.sma20)})，短中期趨勢偏多")
        elif tech.sma20:
            risks.append(f"目前收盤仍在月線 ({fmt_num(tech.sma20)}) 下方，尚未確認翻多")

        if tech.sma60 and tech.close > tech.sma60:
            t_raw += 6.0
        if tech.sma5 and tech.sma20 and tech.sma60 and tech.close > tech.sma5 > tech.sma20 > tech.sma60:
            t_raw += 5.0
            why_buy.append("呈多頭排列（收盤 > 5日 > 月線 > 季線）")
        if tech.macd is not None and tech.macd_signal is not None:
            if tech.macd > tech.macd_signal or (tech.macd_hist is not None and tech.macd_hist > 0):
                t_raw += 5.0
                key_points.append(f"MACD 維持多方（柱狀體 {fmt_signed(tech.macd_hist, 2)}）")
        if tech.rsi14 is not None:
            if 48 <= tech.rsi14 <= 68:
                t_raw += 4.0
            elif tech.rsi14 > 76:
                t_raw -= 2.0
                risks.append(f"RSI14={fmt_num(tech.rsi14, 1)} 偏熱，追高易遇短線震盪")
        if tech.volume_ratio_20d is not None and tech.volume_ratio_20d >= 1.15 and (quote.change_pct or 0) > 0:
            t_raw += 2.0
            key_points.append(f"價漲量增，量比達 20 日均量 {fmt_num(tech.volume_ratio_20d, 2)} 倍")
        if tech.ma20_bias_pct is not None and tech.ma20_bias_pct > 13.0:
            t_raw -= 3.0
            risks.append(f"月線正乖離達 {fmt_signed(tech.ma20_bias_pct, 1, '%')}，宜等拉回再觀察")

    trend_score = round(max(0.0, min(max_trend, t_raw * (max_trend / 30.0))), 1)

    # 2. Institutional Chips (raw max 30)
    c_raw = 0.0
    streak = inst_streak or {}
    total_inst = quote.total_inst_net_lots
    if total_inst is not None:
        if total_inst > 0:
            c_raw += 8.0
            if total_inst >= 500:
                c_raw += 6.0
            if total_inst >= 2000:
                c_raw += 4.0
            why_buy.append(
                f"三大法人單日合計買超 {fmt_num(total_inst, 0)} 張"
                f"（外資 {fmt_signed(quote.foreign_net_lots, 0)}、投信 {fmt_signed(quote.trust_net_lots, 0)}）"
            )
        elif total_inst < -500:
            risks.append(f"三大法人單日賣超 {fmt_num(abs(total_inst), 0)} 張，籌碼面偏逆風")

    if (quote.trust_net_lots or 0) > 100:
        c_raw += 6.0
        key_points.append(f"投信進場買超 {fmt_num(quote.trust_net_lots, 0)} 張，具備本土資金鎖碼動能")
    if (quote.foreign_net_lots or 0) > 300:
        c_raw += 4.0
    if (streak.get("foreign_streak_days", 0) >= 2) or (streak.get("trust_streak_days", 0) >= 2):
        c_raw += 2.0
        f_d = streak.get("foreign_streak_days", 0)
        t_d = streak.get("trust_streak_days", 0)
        f_txt = f"外資連{'買' if f_d >= 0 else '賣'} {abs(f_d)} 日"
        t_txt = f"投信連{'買' if t_d >= 0 else '賣'} {abs(t_d)} 日"
        key_points.append(f"近期籌碼動態（{f_txt}、{t_txt}）")
    if (
        quote.foreign_net_lots is not None
        and quote.trust_net_lots is not None
        and (
            (quote.foreign_net_lots >= 1000 and quote.trust_net_lots <= -1000)
            or (quote.foreign_net_lots <= -1000 and quote.trust_net_lots >= 1000)
        )
    ):
        risks.append("外資與投信出現明顯土洋對作（買賣方向分歧逾千張），留意籌碼換手震盪")
    if quote.margin_net_change_lots is not None and quote.margin_net_change_lots <= 500:
        c_raw += 2.0
    elif quote.margin_net_change_lots is not None and quote.margin_net_change_lots > 2500:
        c_raw -= 3.0
        risks.append(f"融資單日大增 {quote.margin_net_change_lots:,} 張，留意散戶追價過熱")

    chips_score = round(max(0.0, min(max_chips, c_raw * (max_chips / 30.0))), 1)

    # 3. Fundamentals & Valuation (raw max 25)
    f_raw = 0.0
    if quote.revenue_yoy_pct is not None:
        if quote.revenue_yoy_pct >= 20.0:
            f_raw += 12.0
            why_buy.append(f"{quote.revenue_month or '最新'}月營收年增 {fmt_signed(quote.revenue_yoy_pct, 1, '%')}，業績具明顯成長")
        elif quote.revenue_yoy_pct >= 5.0:
            f_raw += 8.0
            why_buy.append(f"{quote.revenue_month or '最新'}月營收維持年增 {fmt_signed(quote.revenue_yoy_pct, 1, '%')}")
        elif quote.revenue_yoy_pct > 0:
            f_raw += 4.0
        else:
            risks.append(f"最新月營收年減 {fmt_num(abs(quote.revenue_yoy_pct), 1)}%，基本面動能尚待觀察")

    if (quote.revenue_mom_pct or 0) > 0:
        f_raw += 4.0
    if quote.pe_ratio is not None and 0 < quote.pe_ratio <= 22:
        f_raw += 6.0
        key_points.append(f"本益比 {fmt_num(quote.pe_ratio, 1)} 倍，估值尚屬合理區間")
    elif quote.pe_ratio is not None and 22 < quote.pe_ratio <= 35:
        f_raw += 3.0
    elif quote.pe_ratio is not None and quote.pe_ratio > 50:
        risks.append(f"本益比達 {fmt_num(quote.pe_ratio, 1)} 倍，估值偏高須靠高成長支撐")

    if (quote.dividend_yield or 0) >= 4.0:
        f_raw += 3.0
        key_points.append(f"現金殖利率約 {fmt_num(quote.dividend_yield, 2, '%')}，具下檔防禦性")

    fund_score = round(max(0.0, min(max_fund, f_raw * (max_fund / 25.0))), 1)

    # 4. Catalysts & Risk Hygiene (raw max 15)
    k_raw = 0.0
    if is_watchlist:
        k_raw += 3.0
    if news:
        k_raw += 4.0
        key_points.append(f"最新消息／重訊：{news[0].title[:50]}")
    if (quote.trade_value_twd or 0) >= 5e8:
        k_raw += 4.0
    elif (quote.trade_value_twd or 0) >= 1e8:
        k_raw += 2.0

    # Penalize chasing >8.5% intraday surge
    if quote.change_pct is not None and quote.change_pct >= 8.5:
        k_raw -= 2.0
        risks.append(f"當日大漲 {fmt_signed(quote.change_pct, 2, '%')}，隔日容易出現獲利了結震盪")
    else:
        k_raw += 4.0

    cat_score = round(max(0.0, min(max_cat, k_raw * (max_cat / 15.0))), 1)

    total = round(trend_score + chips_score + fund_score + cat_score, 1)

    entry_zone = _compute_entry_zone(quote.close, tech)
    invalidation = _compute_invalidation(quote.close, tech)

    if not why_buy:
        why_buy.append("綜合流動性與多因子評分相對穩健，可列為追蹤觀察標的")
    if not risks:
        risks.append("仍需留意大盤系統性回檔與外資匯率波動風險")

    return CandidatePick(
        quote=quote,
        technicals=tech,
        news=news,
        total_score=total,
        score_breakdown={
            "趨勢動能": trend_score,
            "法人籌碼": chips_score,
            "基本面估值": fund_score,
            "催化與風控": cat_score,
        },
        why_buy=why_buy,
        key_points=key_points,
        risks=risks,
        watch_entry_zone=entry_zone,
        invalidation_level=invalidation,
    )


def _compute_entry_zone(close: float | None, tech: TechnicalSnapshot | None) -> str:
    if close is None:
        return "待盤中量價確認"
    if tech and tech.sma5 and tech.sma20:
        low_edge = min(tech.sma5, tech.sma20)
        high_edge = max(tech.sma5, close)
        if tech.ma20_bias_pct is not None and tech.ma20_bias_pct > 8.0:
            return f"勿追高，觀察拉回 {fmt_num(tech.sma10 or tech.sma20)}–{fmt_num(tech.sma5)} 縮量守穩再分批"
        return f"觀察區間 {fmt_num(low_edge)}–{fmt_num(high_edge)}（守穩不破量縮切入）"
    return f"參考現價 {fmt_num(close)} 附近分批觀察"


def _compute_invalidation(close: float | None, tech: TechnicalSnapshot | None) -> float | None:
    if close is None:
        return None
    floors: list[float] = []
    if tech and tech.sma20:
        floors.append(tech.sma20 * 0.975)
    if tech and tech.atr14:
        floors.append(close - 2.0 * tech.atr14)
    floors.append(close * 0.92)
    below = [f for f in floors if f < close]
    return round(max(below), 2) if below else round(close * 0.92, 2)
