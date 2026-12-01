"""Synthesize verified market/holding/candidate data into an organized, scannable daily brief."""

from __future__ import annotations

import json
from dataclasses import asdict
from typing import Any

from tw_stock_agent.llm.client import MultiLlmClient, resolve_llm_config
from tw_stock_agent.models import AnalysisBundle, DailyBrief
from tw_stock_agent.utils.http import HttpClient
from tw_stock_agent.utils.parsing import fmt_num, fmt_signed


DISCLAIMER_TEXT = (
    "本報告由程式自動彙整公開資料與 AI 分析產出，僅供個人研究與決策參考，"
    "不構成任何投資建議或獲利保證。台股交易請依個人風險承受度自行評估與操作。"
)

SYSTEM_PROMPT = """你是一位嚴謹、講重點的台灣股市研究分析師。
你的任務是把已經計算與驗證好的結構化台股數據，整理成**極度有條理、手機好讀、直接回答決策問題**的繁體中文日報 JSON。

【絕對規則】
1. 嚴禁編造任何價格、漲跌幅、本益比、營收或法人張數；只能引用輸入資料中的數字，無資料請寫 N/A。
2. 不要把所有資料堆成一大段！每一項都要條列化、簡潔有力、讓使用者 60 秒抓到重點。
3. 針對每一檔現有持股，必須明確回答：
   - 要不要賣（action: 建議賣出 / 分批減碼 / 觀察警戒 / 續抱）
   - 看到了什麼重點（key_points）
   - 為什麼要考慮賣／何時該賣（why_sell）
   - 賣出或減碼的好處是什麼（sell_benefits，例如鎖定獲利、降低回檔風險、釋放資金換強勢股、控制最大虧損等）
   - 如果續抱，關鍵防守價位與條件（hold_and_defense）
4. 針對候選買進標的，必須明確回答：
   - 可以買什麼（code, name）
   - 為什麼買（why_buy：整合技術面、法人籌碼、營收基本面與消息催化）
   - 看到了什麼關鍵亮點與風險（key_points, risks）
   - 建議觀察進場區間與失效停損線（watch_entry_zone, invalidation_level）
5. 嚴格只輸出一個合法 JSON 物件，結構如下：
{
  "market_headline": "一句話總結今日台股與美股聯動重點",
  "market_summary": "3~4 句條理清楚的盤勢整理（含大盤、櫃買、美股費半/TSM ADR、外資投信資金流向）",
  "action_plan_today": "今日操作建議與建議資金水位",
  "holdings_briefs": [
    {
      "code": "股票代號",
      "name": "股票名稱",
      "action": "建議賣出 | 分批減碼 | 觀察警戒 | 續抱",
      "key_points": ["重點1", "重點2"],
      "why_sell": "為什麼賣或達到什麼條件該賣",
      "sell_benefits": ["賣的好處1", "賣的好處2"],
      "hold_and_defense": "續抱理由與防守觀察價"
    }
  ],
  "buy_picks": [
    {
      "code": "股票代號",
      "name": "股票名稱",
      "why_buy": ["買進理由1", "買進理由2"],
      "key_points": ["看到什麼重點1", "重點2"],
      "risks": ["風險提醒"],
      "watch_entry_zone": "建議觀察進場區間",
      "invalidation_level": "失效/停損觀察價"
    }
  ],
  "catalysts_and_risks": ["今日市場關鍵催化或風險1", "重點2", "重點3"]
}"""


def _compact_bundle_for_llm(bundle: AnalysisBundle) -> dict[str, Any]:
    return {
        "market_date": bundle.market_date,
        "mode": bundle.mode,
        "macro": asdict(bundle.macro),
        "holdings": [
            {
                "code": h.position.code,
                "name": h.position.name,
                "shares": h.position.shares,
                "avg_cost": h.position.avg_cost,
                "thesis": h.position.thesis,
                "deterministic_action": h.action,
                "urgency": h.urgency,
                "unrealized_pnl_pct": h.unrealized_pnl_pct,
                "unrealized_pnl_twd": h.unrealized_pnl_twd,
                "defense_price": h.defense_price,
                "quote": asdict(h.quote) if h.quote else None,
                "technicals": asdict(h.technicals) if h.technicals else None,
                "sell_reasons": h.sell_reasons,
                "sell_benefits": h.sell_benefits,
                "hold_reasons": h.hold_reasons,
                "key_points": h.key_points,
                "news": [{"title": n.title, "source": n.source} for n in h.news],
            }
            for h in bundle.holdings
        ],
        "top_buy_candidates": [
            {
                "code": c.quote.code,
                "name": c.quote.name,
                "market": c.quote.market,
                "total_score": c.total_score,
                "score_breakdown": c.score_breakdown,
                "quote": asdict(c.quote),
                "technicals": asdict(c.technicals) if c.technicals else None,
                "why_buy": c.why_buy,
                "key_points": c.key_points,
                "risks": c.risks,
                "watch_entry_zone": c.watch_entry_zone,
                "invalidation_level": c.invalidation_level,
                "news": [{"title": n.title, "source": n.source} for n in c.news],
            }
            for c in bundle.candidates
        ],
        "data_warnings": bundle.data_warnings,
    }


def synthesize_brief(
    bundle: AnalysisBundle,
    allow_fallback: bool = True,
    llm_client: MultiLlmClient | None = None,
) -> DailyBrief:
    cfg = resolve_llm_config()
    if llm_client is None:
        llm_client = MultiLlmClient(HttpClient(timeout_sec=45.0), cfg=cfg)

    if llm_client.cfg.provider != "rule_based":
        compact = _compact_bundle_for_llm(bundle)
        user_prompt = (
            "請根據以下已驗證的台股與總經數據，整理成規範 JSON 報告：\n"
            + json.dumps(compact, ensure_ascii=False, indent=2)
        )
        try:
            data = llm_client.generate_structured_json(SYSTEM_PROMPT, user_prompt)
            return _brief_from_llm_json(data, bundle, provider_label=f"{llm_client.cfg.provider} ({llm_client.cfg.model})")
        except Exception as exc:
            if not allow_fallback:
                raise
            return _synthesize_rule_based(
                bundle,
                provider_label=f"rule_based (fallback: {llm_client.cfg.provider} error: {type(exc).__name__})",
            )

    return _synthesize_rule_based(bundle, provider_label="rule_based")


def _brief_from_llm_json(
    data: dict[str, Any],
    bundle: AnalysisBundle,
    provider_label: str,
) -> DailyBrief:
    fallback = _synthesize_rule_based(bundle, provider_label=provider_label)
    return DailyBrief(
        generated_at=bundle.generated_at,
        market_date=bundle.market_date,
        llm_provider_used=provider_label,
        market_headline=str(data.get("market_headline") or fallback.market_headline),
        market_summary=str(data.get("market_summary") or fallback.market_summary),
        action_plan_today=str(data.get("action_plan_today") or fallback.action_plan_today),
        holdings_briefs=data.get("holdings_briefs") if isinstance(data.get("holdings_briefs"), list) else fallback.holdings_briefs,
        buy_picks=data.get("buy_picks") if isinstance(data.get("buy_picks"), list) else fallback.buy_picks,
        catalysts_and_risks=data.get("catalysts_and_risks") if isinstance(data.get("catalysts_and_risks"), list) else fallback.catalysts_and_risks,
        disclaimer=DISCLAIMER_TEXT,
        bundle=bundle,
    )


def _synthesize_rule_based(bundle: AnalysisBundle, provider_label: str) -> DailyBrief:
    m = bundle.macro
    market_headline = (
        f"加權 {fmt_num(m.taiex_close)} ({fmt_signed(m.taiex_change_pct, 2, '%')}) ｜ "
        f"費半 {fmt_signed(m.sox_change_pct, 2, '%')} ｜ "
        f"三大法人 {fmt_signed(m.total_inst_market_net_bil, 1, ' 億')} ｜ "
        f"{m.market_regime}"
    )

    market_summary = (
        f"• 臺股表現：加權指數收 {fmt_num(m.taiex_close)}（{fmt_signed(m.taiex_change_pct, 2, '%')}），"
        f"櫃買指數 {fmt_num(m.tpex_close)}（{fmt_signed(m.tpex_change_pct, 2, '%')}）。\n"
        f"• 國際領先指標：費半 {fmt_signed(m.sox_change_pct, 2, '%')}、那指 {fmt_signed(m.nasdaq_change_pct, 2, '%')}、"
        f"台積電 ADR {fmt_num(m.tsm_adr_price)}（{fmt_signed(m.tsm_adr_change_pct, 2, '%')}）、"
        f"美元/台幣 {fmt_num(m.usd_twd, 2)}、VIX {fmt_num(m.vix_close, 1)}。\n"
        f"• 三大法人現貨買賣超：外資 {fmt_signed(m.foreign_market_net_bil, 1, '億')}、"
        f"投信 {fmt_signed(m.trust_market_net_bil, 1, '億')}、"
        f"自營商 {fmt_signed(m.dealer_market_net_bil, 1, '億')}，合計 {fmt_signed(m.total_inst_market_net_bil, 1, '億')}。"
    )

    mode_note = (
        "（盤前提醒：整股委託 08:30–13:30／盤中零股 09:00–13:30／盤後定價與零股 14:30）"
        if bundle.mode == "pre_market"
        else "（盤後彙整：供隔日 08:30 開盤與 09:00 零股盤參考）"
    )
    action_plan_today = f"市場格局判定為「{m.market_regime}」，建議參考總持股水位：{m.suggested_exposure}。{mode_note}"

    holdings_briefs: list[dict[str, Any]] = []
    for h in bundle.holdings:
        why_sell = "；".join(h.sell_reasons)
        hold_def = (
            f"防守價參考：{fmt_num(h.defense_price)}。"
            + (" 續抱支撐：" + "；".join(h.hold_reasons[:2]) if h.hold_reasons else "")
        )
        holdings_briefs.append(
            {
                "code": h.position.code,
                "name": h.position.name,
                "action": h.action,
                "urgency": h.urgency,
                "unrealized_pnl_pct": h.unrealized_pnl_pct,
                "total_return_with_div_pct": h.total_return_with_div_pct,
                "position_value_twd": h.position_value_twd,
                "currency": h.currency,
                "key_points": h.key_points[:4],
                "why_sell": why_sell,
                "sell_benefits": h.sell_benefits[:3],
                "hold_and_defense": hold_def,
            }
        )

    buy_picks: list[dict[str, Any]] = []
    for c in bundle.candidates:
        q = c.quote
        t = c.technicals
        pts = list(c.key_points)
        pts.insert(
            0,
            f"現價 {fmt_num(q.close)}（{fmt_signed(q.change_pct, 2, '%')}），"
            f"多因子總分 {c.total_score}/100（趨勢{c.score_breakdown.get('趨勢動能', 0)} / "
            f"籌碼{c.score_breakdown.get('法人籌碼', 0)} / 基本面{c.score_breakdown.get('基本面估值', 0)}）",
        )
        if t:
            pts.append(f"均線狀態：{t.trend_label}（月線 {fmt_num(t.sma20)} / RSI14={fmt_num(t.rsi14, 1)}）")
        buy_picks.append(
            {
                "code": q.code,
                "name": q.name,
                "market": q.market,
                "total_score": c.total_score,
                "why_buy": c.why_buy[:4],
                "key_points": pts[:4],
                "risks": c.risks[:2],
                "watch_entry_zone": c.watch_entry_zone,
                "invalidation_level": fmt_num(c.invalidation_level),
            }
        )

    catalysts_and_risks = [f"[{n.source}] {n.title}" for n in m.headlines[:4]]
    for w in bundle.data_warnings:
        catalysts_and_risks.append(f"⚠️ 資料提醒：{w}")
    if not catalysts_and_risks:
        catalysts_and_risks = ["今日暫無重大突發異常訊息，維持依循均線與法人籌碼紀律操作。"]

    return DailyBrief(
        generated_at=bundle.generated_at,
        market_date=bundle.market_date,
        llm_provider_used=provider_label,
        market_headline=market_headline,
        market_summary=market_summary,
        action_plan_today=action_plan_today,
        holdings_briefs=holdings_briefs,
        buy_picks=buy_picks,
        catalysts_and_risks=catalysts_and_risks,
        disclaimer=DISCLAIMER_TEXT,
        bundle=bundle,
    )
