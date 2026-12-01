"""Deterministic holdings evaluator: should you sell/trim/hold, why, and benefits of selling."""

from __future__ import annotations

from typing import Any

from tw_stock_agent.models import (
    HoldingPosition,
    HoldingVerdict,
    MarketQuote,
    NewsItem,
    TechnicalSnapshot,
)
from tw_stock_agent.utils.parsing import (
    estimate_tw_sell_net_pnl_pct,
    fmt_num,
    fmt_signed,
    is_us_symbol,
)


def _fmt_shares(shares: float) -> str:
    if abs(shares - round(shares)) < 1e-6:
        return f"{int(round(shares)):,} 股"
    return f"{shares:,.5f}".rstrip("0").rstrip(".") + " 股"


def evaluate_holding(
    position: HoldingPosition,
    quote: MarketQuote | None,
    tech: TechnicalSnapshot | None,
    news: list[NewsItem],
    rules: dict[str, Any],
    inst_streak: dict[str, Any] | None = None,
    usd_twd: float | None = None,
) -> HoldingVerdict:
    stop_loss_pct = float(rules.get("stop_loss_pct", -8.0))
    take_profit_pnl_pct = float(rules.get("take_profit_pnl_pct", 20.0))
    overbought_rsi = float(rules.get("overbought_rsi", 74.0))
    extreme_bias = float(rules.get("extreme_ma20_bias_pct", 14.0))
    heavy_sell_lots = float(rules.get("heavy_inst_sell_lots", -1500))
    ma20_breakdown_alert = bool(rules.get("ma20_breakdown_alert", True))

    currency = (
        quote.currency
        if quote
        else ("USD" if position.market == "US" or is_us_symbol(position.code) else "TWD")
    )
    prefix = "US$" if currency == "USD" else "NT$"
    close = quote.close if quote and quote.close is not None else (tech.close if tech else None)

    has_cost = position.avg_cost is not None and position.avg_cost > 0
    if close is not None and has_cost and position.avg_cost is not None:
        if currency == "USD":
            net_pnl_pct = ((close - position.avg_cost) / position.avg_cost) * 100.0
        else:
            net_pnl_pct = estimate_tw_sell_net_pnl_pct(position.avg_cost, close)
        raw_pnl = (close - position.avg_cost) * position.shares
        pnl_twd = round(raw_pnl * (usd_twd or 32.5) if currency == "USD" else raw_pnl, 0)
    else:
        net_pnl_pct = None
        pnl_twd = None

    pos_val_native = (close * position.shares) if (close is not None and position.shares > 0) else None
    pos_val_twd = (
        round(pos_val_native * (usd_twd or 32.5) if currency == "USD" else pos_val_native, 0)
        if pos_val_native is not None
        else None
    )

    total_return_with_div_pct: float | None = None
    if (
        position.dividends_received > 0
        and has_cost
        and position.avg_cost is not None
        and pos_val_native is not None
        and position.shares > 0
    ):
        total_cost_native = position.avg_cost * position.shares
        if total_cost_native > 0:
            total_return_with_div_pct = round(
                ((pos_val_native + position.dividends_received - total_cost_native) / total_cost_native) * 100.0,
                2,
            )

    sell_reasons: list[str] = []
    trim_reasons: list[str] = []
    hold_reasons: list[str] = []
    key_points: list[str] = []

    if close is not None:
        shares_str = _fmt_shares(position.shares)
        val_str = (
            f"US${pos_val_native:,.2f} / 約 NT${pos_val_twd:,.0f}"
            if currency == "USD" and pos_val_native is not None and pos_val_twd is not None
            else (f"NT${pos_val_twd:,.0f}" if pos_val_twd is not None else "N/A")
        )
        if has_cost and position.avg_cost is not None:
            div_txt = (
                f"；含累積配息 {prefix}{position.dividends_received:,.0f} 後含息報酬 {fmt_signed(total_return_with_div_pct, 2, '%')}"
                if total_return_with_div_pct is not None
                else ""
            )
            key_points.append(
                f"現價 {prefix}{fmt_num(close)}（日漲跌 {fmt_signed(quote.change_pct if quote else None, 2, '%')}），"
                f"持有 {shares_str}（市值 {val_str}），成本 {prefix}{fmt_num(position.avg_cost)}，不含息估計損益 {fmt_signed(net_pnl_pct, 2, '%')}{div_txt}"
            )
        else:
            key_points.append(
                f"現價 {prefix}{fmt_num(close)}（日漲跌 {fmt_signed(quote.change_pct if quote else None, 2, '%')}），"
                f"持有 {shares_str}（市值約 {val_str}，未填成本故以線型與籌碼診斷）"
            )
        if currency == "TWD" and 0 < position.shares < 1000:
            key_points.append("零股執行提醒：盤中零股 09:00–13:30 撮合較即時、盤後零股 13:40–14:30 於 14:30 一次撮合")

    # 1. Hard stop loss or custom stop loss
    if close is not None and position.custom_stop_loss and close <= position.custom_stop_loss:
        sell_reasons.append(f"現價 {prefix}{fmt_num(close)} 已跌破自訂防守價 {prefix}{fmt_num(position.custom_stop_loss)}")
    elif net_pnl_pct is not None and net_pnl_pct <= stop_loss_pct:
        sell_reasons.append(f"估算淨損益 {fmt_signed(net_pnl_pct, 2, '%')} 已觸及停損參考線 ({stop_loss_pct:.1f}%)")

    # 2. Technical trend & momentum checks
    if tech is not None and close is not None:
        key_points.append(
            f"技術面：{tech.trend_label}（月線 MA20={fmt_num(tech.sma20)}, 季線 MA60={fmt_num(tech.sma60)}, "
            f"RSI14={fmt_num(tech.rsi14, 1)}, 乖離={fmt_signed(tech.ma20_bias_pct, 1, '%')}）"
        )
        if tech.sma20 and tech.sma60 and close < tech.sma20 and close < tech.sma60:
            sell_reasons.append(
                f"收盤價同時跌破月線 ({fmt_num(tech.sma20)}) 與季線 ({fmt_num(tech.sma60)})，中期趨勢轉空"
            )
        elif ma20_breakdown_alert and tech.sma20 and close < tech.sma20:
            if (tech.volume_ratio_20d or 1.0) >= 1.25:
                sell_reasons.append(
                    f"帶量跌破月線 {fmt_num(tech.sma20)}（量比 {fmt_num(tech.volume_ratio_20d, 2)}x），短線轉弱壓力較大"
                )
            else:
                trim_reasons.append(f"跌破月線 {fmt_num(tech.sma20)}，短線動能轉弱需留意是否站回")

        if tech.sma20 and close >= tech.sma20:
            hold_reasons.append(f"股價仍守在月線 {fmt_num(tech.sma20)} 之上，短中期結構尚穩")
        if tech.sma60 and close >= tech.sma60:
            hold_reasons.append(f"季線 {fmt_num(tech.sma60)} 維持多頭支撐")

        # Overheated / take-profit signals (works even without avg_cost if strongly overheated!)
        is_overheated = (
            (tech.rsi14 is not None and tech.rsi14 >= overbought_rsi)
            or (tech.ma20_bias_pct is not None and tech.ma20_bias_pct >= extreme_bias)
        )
        if is_overheated and (net_pnl_pct is None or net_pnl_pct >= 10.0):
            trim_reasons.append(
                f"短線過熱（RSI14={fmt_num(tech.rsi14, 1)}、月線正乖離={fmt_signed(tech.ma20_bias_pct, 1, '%')}），隨時容易出現技術性回檔"
            )
        if tech.macd_hist is not None and tech.macd_hist < 0:
            key_points.append(f"MACD 柱狀體為負值 ({fmt_num(tech.macd_hist, 2)})，短線動能降溫")

    # 3. Target price check
    if close is not None and position.target_price and close >= position.target_price:
        trim_reasons.append(f"已達預設目標價 {prefix}{fmt_num(position.target_price)}，可評估分批實現獲利")

    # 4. Institutional & margin flow (TWSE/TPEx)
    streak = inst_streak or {}
    if quote is not None and currency == "TWD":
        inst_parts = []
        if quote.foreign_net_lots is not None:
            inst_parts.append(f"外資 {fmt_signed(quote.foreign_net_lots, 0)}張")
        if quote.trust_net_lots is not None:
            inst_parts.append(f"投信 {fmt_signed(quote.trust_net_lots, 0)}張")
        if quote.total_inst_net_lots is not None:
            inst_parts.append(f"合計 {fmt_signed(quote.total_inst_net_lots, 0)}張")
        if inst_parts:
            streak_txt = ""
            if streak.get("foreign_streak_days"):
                streak_txt += f"（外資連{'買' if streak['foreign_streak_days']>0 else '賣'}{abs(streak['foreign_streak_days'])}日"
                if streak.get("trust_streak_days"):
                    streak_txt += f"、投信連{'買' if streak['trust_streak_days']>0 else '賣'}{abs(streak['trust_streak_days'])}日"
                streak_txt += "）"
            key_points.append(f"籌碼面：{' / '.join(inst_parts)}{streak_txt}")

        if quote.total_inst_net_lots is not None and quote.total_inst_net_lots <= heavy_sell_lots:
            trim_reasons.append(f"三大法人單日大幅賣超 {fmt_num(abs(quote.total_inst_net_lots), 0)} 張，籌碼出現鬆動")
        elif (streak.get("foreign_streak_days", 0) <= -3) and (streak.get("trust_streak_days", 0) <= 0):
            trim_reasons.append(f"外資已連續賣超 {abs(streak['foreign_streak_days'])} 個交易日且未見投信承接")
        elif (quote.total_inst_net_lots or 0) > 200:
            hold_reasons.append(f"三大法人當日買超 {fmt_num(quote.total_inst_net_lots, 0)} 張，籌碼仍具支撐")

        # Fundamentals (stocks only; ETFs legitimately omit these)
        if quote.revenue_yoy_pct is not None:
            key_points.append(
                f"基本面：{quote.revenue_month or '最新'}月營收 YoY {fmt_signed(quote.revenue_yoy_pct, 1, '%')}、"
                f"PE {fmt_num(quote.pe_ratio, 1)}、殖利率 {fmt_num(quote.dividend_yield, 2, '%')}"
            )
            if quote.revenue_yoy_pct <= -15.0:
                trim_reasons.append(f"最新月營收年減 {fmt_num(abs(quote.revenue_yoy_pct), 1)}%，基本面動能明顯轉弱")
            elif quote.revenue_yoy_pct >= 15.0:
                hold_reasons.append(f"最新月營收年增 {fmt_signed(quote.revenue_yoy_pct, 1, '%')}，基本面動能維持成長")

    if news:
        key_points.append(f"近期消息：[{news[0].source}] {news[0].title[:45]}")

    # 5. Determine action, urgency, defense price, and concrete benefits of selling
    if sell_reasons:
        action = "建議賣出"
        urgency = "高"
    elif len(trim_reasons) >= 2 or (trim_reasons and (net_pnl_pct or 0) >= take_profit_pnl_pct):
        action = "分批減碼"
        urgency = "中"
    elif trim_reasons:
        action = "觀察警戒"
        urgency = "中"
    else:
        action = "續抱"
        urgency = "低"

    defense_price = _compute_defense_price(position, tech, close)
    combined_sell = sell_reasons + trim_reasons
    sell_benefits = _build_sell_benefits(
        action=action,
        net_pnl_pct=net_pnl_pct,
        pos_val_twd=pos_val_twd,
        defense_price=defense_price,
        prefix=prefix,
        has_overheat=any("過熱" in r or "目標價" in r for r in trim_reasons),
    )

    if not combined_sell:
        if currency == "USD":
            combined_sell = [
                f"目前多頭結構尚穩；但若後續收盤跌破防守價 {prefix}{fmt_num(defense_price)} 或那斯達克／美股科技轉弱，則構成減碼或賣出條件。"
            ]
        else:
            combined_sell = [
                f"目前尚無立即破線訊號；但若後續收盤跌破防守價 {prefix}{fmt_num(defense_price)} 或法人轉為連續大賣，則構成賣出條件。"
            ]

    return HoldingVerdict(
        position=position,
        quote=quote,
        technicals=tech,
        news=news,
        action=action,
        urgency=urgency,
        unrealized_pnl_pct=round(net_pnl_pct, 2) if net_pnl_pct is not None else None,
        unrealized_pnl_twd=pnl_twd,
        defense_price=defense_price,
        sell_reasons=combined_sell,
        sell_benefits=sell_benefits,
        hold_reasons=hold_reasons or ["暫無顯著多頭優勢，需密切盯緊防守線。"],
        key_points=key_points,
        position_value_twd=pos_val_twd,
        currency=currency,
        total_return_with_div_pct=total_return_with_div_pct,
    )


def _compute_defense_price(
    position: HoldingPosition,
    tech: TechnicalSnapshot | None,
    close: float | None,
) -> float | None:
    if position.custom_stop_loss:
        return round(position.custom_stop_loss, 2)
    candidates: list[float] = []
    if tech and tech.sma20:
        candidates.append(tech.sma20 * 0.985)
    if tech and tech.atr14 and close:
        candidates.append(close - 2.0 * tech.atr14)
    if position.avg_cost and position.avg_cost > 0:
        candidates.append(position.avg_cost * 0.92)
    if not candidates:
        return None
    if close:
        below = [c for c in candidates if c < close]
        if below:
            return round(max(below), 2)
    return round(max(candidates), 2)


def _build_sell_benefits(
    action: str,
    net_pnl_pct: float | None,
    pos_val_twd: float | None,
    defense_price: float | None,
    prefix: str,
    has_overheat: bool,
) -> list[str]:
    cash_str = f"約 NT${pos_val_twd:,.0f}" if pos_val_twd else "該筆部位資金"

    if net_pnl_pct is not None and net_pnl_pct > 5.0:
        benefits = [
            f"鎖定既得獲利（目前估算報酬 {fmt_signed(net_pnl_pct, 1, '%')}），把帳面盈餘轉為真實現金，避免回檔吐回利潤",
            f"若減碼 1/3～1/2 或全數出場，可回收部分資金（全數{cash_str}），提高現金水位並保留逢低回補或換買強勢股的主動權",
        ]
        if has_overheat:
            benefits.append("在 RSI／正乖離偏高時分批落袋為安，顯著降低短線急殺回測月線的心理壓力")
        return benefits

    if action in ("建議賣出", "分批減碼"):
        return [
            "嚴守紀律控制回撤／風險，避免小幅回檔演變為大幅套牢",
            f"釋放{cash_str}與等待的時間成本，將資金轉配置給趨勢與動能更強的標的",
            "在高乖離或破線階段適度降低部位，可顯著降低整體資產波動",
        ]

    return [
        f"預先設定好若跌破 {prefix}{fmt_num(defense_price)} 的移動停利／停損出場計畫，屆時賣出能守住現有市值（{cash_str}）並避免情緒化猶豫",
        "保有在動能轉弱時彈性換股或拉高現金水位的空間，不被單一標的套住流動性",
    ]
