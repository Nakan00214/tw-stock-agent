"""Formatters for WhatsApp mobile digest, Markdown report, and self-contained HTML dashboard."""

from __future__ import annotations

import base64
import html
from pathlib import Path
from typing import Any

from tw_stock_agent.models import DailyBrief
from tw_stock_agent.utils.parsing import fmt_num, fmt_signed


def _action_emoji(action: str) -> str:
    if "賣出" in action:
        return "🔴"
    if "減碼" in action:
        return "🟠"
    if "警戒" in action:
        return "🟡"
    return "🟢"


def format_whatsapp_digest(brief: DailyBrief, public_report_url: str = "") -> str:
    """Format an ultra-scannable WhatsApp message using *bold* sections and short bullets."""
    lines: list[str] = [
        f"📊 *台股 AI 每日投資簡報* ({brief.market_date})",
        f"_{brief.market_headline}_",
        "",
        "1️⃣ *【今日重點與操作水位】*",
        brief.market_summary,
        f"👉 *操作建議*：{brief.action_plan_today}",
        "",
        "2️⃣ *【持股診斷：要不要賣？】*",
    ]

    if not brief.holdings_briefs:
        lines.append("• 目前未設定持股（可於 config/portfolio.yaml 新增）。")
    else:
        for h in brief.holdings_briefs:
            badge = _action_emoji(str(h.get("action", "")))
            pnl = h.get("unrealized_pnl_pct")
            div_pnl = h.get("total_return_with_div_pct")
            val_twd = h.get("position_value_twd")
            if div_pnl is not None:
                pnl_txt = f"｜不含息 {fmt_signed(pnl, 1, '%')} / 含息 {fmt_signed(div_pnl, 1, '%')}"
            elif pnl is not None:
                pnl_txt = f"｜估計損益 {fmt_signed(pnl, 1, '%')}"
            elif val_twd is not None:
                pnl_txt = f"｜市值約 NT${val_twd:,.0f}"
            else:
                pnl_txt = ""
            lines.append(f"{badge} *{h.get('code')} {h.get('name')}* → *{h.get('action')}*{pnl_txt}")
            for pt in (h.get("key_points") or [])[:2]:
                lines.append(f"  • 重點：{pt}")
            if h.get("why_sell"):
                lines.append(f"  • *賣出評估*：{h['why_sell']}")
            benefits = h.get("sell_benefits") or []
            if benefits:
                lines.append(f"  • *賣的好處*：{benefits[0]}")
                for extra_b in benefits[1:2]:
                    lines.append(f"    - {extra_b}")
            if h.get("hold_and_defense"):
                lines.append(f"  • 防守／續抱：{h['hold_and_defense']}")
            lines.append("")

    lines.append("3️⃣ *【精選觀察：可以買什麼？】*")
    if not brief.buy_picks:
        lines.append("• 今日無符合多因子門檻之優先候選標的。")
    else:
        for idx, p in enumerate(brief.buy_picks, start=1):
            score_txt = f"（{p['total_score']}分）" if p.get("total_score") is not None else ""
            lines.append(f"🎯 *{idx}. {p.get('code')} {p.get('name')}*{score_txt}")
            for wb in (p.get("why_buy") or [])[:3]:
                lines.append(f"  • *為什麼買*：{wb}")
            for kp in (p.get("key_points") or [])[:2]:
                lines.append(f"  • 亮點：{kp}")
            lines.append(f"  • 觀察區間：{p.get('watch_entry_zone', 'N/A')}")
            lines.append(f"  • 失效停損：{p.get('invalidation_level', 'N/A')}")
            for rk in (p.get("risks") or [])[:1]:
                lines.append(f"  • ⚠️ 風險：{rk}")
            lines.append("")

    lines.append("4️⃣ *【關鍵消息與風險提醒】*")
    for item in brief.catalysts_and_risks[:4]:
        lines.append(f"• {item}")

    if public_report_url.strip():
        lines.append("")
        lines.append(f"🌐 完整圖表與詳細報告：{public_report_url.strip()}")

    lines.append("")
    lines.append("🕒 _台股委託：整股 08:30–13:30｜盤中零股 09:00–13:30｜盤後定價/零股 14:30 撮合_")
    lines.append(f"⚠️ _{brief.disclaimer}_")
    return "\n".join(lines).strip()


def format_telegram_digest(
    brief: DailyBrief,
    public_report_url: str = "",
    compact_with_charts: bool = False,
) -> str:
    """Format a scannable Telegram message using safe HTML tags (<b>, <i>, <code>)."""
    mode_tag = "盤前開盤簡報" if brief.bundle.mode == "pre_market" else "盤後完整總結"
    lines: list[str] = [
        f"📊 <b>台股 AI {mode_tag}</b> (<code>{_esc(brief.market_date)}</code>)",
        f"<i>{_esc(brief.market_headline)}</i>",
        "",
    ]

    if compact_with_charts:
        lines.append(f"👉 <b>策略</b>：{_esc(brief.action_plan_today)}")
        lines.append("")
    else:
        lines.extend([
            "1️⃣ <b>【今日重點與操作水位】</b>",
            _esc(brief.market_summary),
            f"👉 <b>操作建議</b>：{_esc(brief.action_plan_today)}",
            "",
        ])

    lines.append("2️⃣ <b>【持股診斷：要不要賣？】</b>")

    if not brief.holdings_briefs:
        lines.append("• 目前未設定持股（可於 <code>config/portfolio.yaml</code> 新增）。")
    else:
        for h in brief.holdings_briefs:
            badge = _action_emoji(str(h.get("action", "")))
            pnl = h.get("unrealized_pnl_pct")
            div_pnl = h.get("total_return_with_div_pct")
            val_twd = h.get("position_value_twd")
            if div_pnl is not None:
                pnl_txt = f"｜不含息 {fmt_signed(pnl, 1, '%')} / 含息 {fmt_signed(div_pnl, 1, '%')}"
            elif pnl is not None:
                pnl_txt = f"｜估計損益 {fmt_signed(pnl, 1, '%')}"
            elif val_twd is not None:
                pnl_txt = f"｜市值約 NT${val_twd:,.0f}"
            else:
                pnl_txt = ""
            lines.append(
                f"{badge} <b>{_esc(h.get('code'))} {_esc(h.get('name'))}</b> → "
                f"<b>{_esc(h.get('action'))}</b>{_esc(pnl_txt)}"
            )
            if compact_with_charts:
                if h.get("why_sell"):
                    lines.append(f"  • 評估：{_esc(h['why_sell'])}")
                benefits = h.get("sell_benefits") or []
                if benefits:
                    lines.append(f"  • <b>賣的好處</b>：{_esc(benefits[0])}")
                if h.get("hold_and_defense"):
                    lines.append(f"  • 防守：{_esc(h['hold_and_defense'])}")
            else:
                for pt in (h.get("key_points") or [])[:3]:
                    lines.append(f"  • 重點：{_esc(pt)}")
                if h.get("why_sell"):
                    lines.append(f"  • <b>賣出評估</b>：{_esc(h['why_sell'])}")
                benefits = h.get("sell_benefits") or []
                if benefits:
                    lines.append(f"  • <b>賣的好處</b>：{_esc(benefits[0])}")
                    for extra_b in benefits[1:2]:
                        lines.append(f"    - {_esc(extra_b)}")
                if h.get("hold_and_defense"):
                    lines.append(f"  • 防守／續抱：{_esc(h['hold_and_defense'])}")
            lines.append("")

    lines.append("3️⃣ <b>【精選觀察：可以買什麼？】</b>")
    if not brief.buy_picks:
        lines.append("• 今日無符合多因子門檻之優先候選標的。")
    else:
        for idx, p in enumerate(brief.buy_picks, start=1):
            score_txt = f"（{p['total_score']}分）" if p.get("total_score") is not None else ""
            lines.append(f"🎯 <b>{idx}. {_esc(p.get('code'))} {_esc(p.get('name'))}</b>{_esc(score_txt)}")
            if compact_with_charts:
                wb_joined = "；".join((p.get("why_buy") or [])[:2])
                if wb_joined:
                    lines.append(f"  • <b>為什麼買</b>：{_esc(wb_joined)}")
                lines.append(
                    f"  • 進場 <code>{_esc(p.get('watch_entry_zone', 'N/A'))}</code>｜"
                    f"停損 <code>{_esc(p.get('invalidation_level', 'N/A'))}</code>"
                )
            else:
                for wb in (p.get("why_buy") or [])[:3]:
                    lines.append(f"  • <b>為什麼買</b>：{_esc(wb)}")
                for kp in (p.get("key_points") or [])[:2]:
                    lines.append(f"  • 亮點：{_esc(kp)}")
                lines.append(f"  • 觀察區間：<code>{_esc(p.get('watch_entry_zone', 'N/A'))}</code>")
                lines.append(f"  • 失效停損：<code>{_esc(p.get('invalidation_level', 'N/A'))}</code>")
                for rk in (p.get("risks") or [])[:1]:
                    lines.append(f"  • ⚠️ 風險：{_esc(rk)}")
            lines.append("")

    max_cat = 2 if compact_with_charts else 4
    if brief.catalysts_and_risks:
        lines.append("4️⃣ <b>【重點消息與提醒】</b>")
        for item in brief.catalysts_and_risks[:max_cat]:
            lines.append(f"• {_esc(item)}")

    if public_report_url.strip():
        lines.append("")
        lines.append(f"🌐 完整圖表與詳細報告：{_esc(public_report_url.strip())}")

    lines.append("")
    lines.append("🕒 <i>委託：整股 08:30–13:30｜盤中零股 09:00–13:30｜盤後定價/零股 14:30 撮合</i>")
    lines.append(f"⚠️ <i>{_esc(brief.disclaimer)}</i>")
    return "\n".join(lines).strip()


def format_markdown_report(brief: DailyBrief) -> str:
    m = brief.bundle.macro
    lines: list[str] = [
        f"# 台股 AI 每日投資簡報 — {brief.market_date}",
        "",
        f"> 產出時間：`{brief.generated_at}` ｜ 分析引擎：`{brief.llm_provider_used}`",
        "",
        f"## 1. 今日盤勢定調",
        f"**{brief.market_headline}**",
        "",
        brief.market_summary,
        "",
        f"- **今日操作策略與水位**：{brief.action_plan_today}",
        "",
        "| 指標 | 數值 / 漲跌 |",
        "| --- | --- |",
        f"| 加權指數 (TAIEX) | {fmt_num(m.taiex_close)} ({fmt_signed(m.taiex_change_pct, 2, '%')}) |",
        f"| 櫃買指數 (TPEx) | {fmt_num(m.tpex_close)} ({fmt_signed(m.tpex_change_pct, 2, '%')}) |",
        f"| 費半 / 那斯達克 | {fmt_signed(m.sox_change_pct, 2, '%')} / {fmt_signed(m.nasdaq_change_pct, 2, '%')} |",
        f"| 台積電 ADR / 台幣匯率 | {fmt_num(m.tsm_adr_price)} ({fmt_signed(m.tsm_adr_change_pct, 2, '%')}) / {fmt_num(m.usd_twd, 2)} |",
        f"| 外資 / 投信 / 合計買賣超 | {fmt_signed(m.foreign_market_net_bil, 1, '億')} / {fmt_signed(m.trust_market_net_bil, 1, '億')} / {fmt_signed(m.total_inst_market_net_bil, 1, '億')} |",
        "",
        "## 2. 持股診斷（要不要賣？為什麼賣？賣的好處？）",
        "",
    ]

    if not brief.holdings_briefs:
        lines.append("目前未設定持股。")
    else:
        for h in brief.holdings_briefs:
            badge = _action_emoji(str(h.get("action", "")))
            pnl = h.get("unrealized_pnl_pct")
            val_twd = h.get("position_value_twd")
            if pnl is not None:
                pnl_txt = f"（估算損益：{fmt_signed(pnl, 2, '%')}）"
            elif val_twd is not None:
                pnl_txt = f"（市值約 NT${val_twd:,.0f}）"
            else:
                pnl_txt = ""
            lines.append(f"### {badge} {h.get('code')} {h.get('name')} — {h.get('action')} {pnl_txt}")
            lines.append("- **看到什麼重點**：")
            for kp in h.get("key_points") or []:
                lines.append(f"  - {kp}")
            lines.append(f"- **要不要賣／為什麼賣**：{h.get('why_sell', '')}")
            lines.append("- **賣出或減碼的好處**：")
            for b in h.get("sell_benefits") or []:
                lines.append(f"  - {b}")
            lines.append(f"- **續抱理由與防守點**：{h.get('hold_and_defense', '')}")
            lines.append("")

    lines.append("## 3. 精選買進觀察（可以買什麼？為什麼買？）")
    lines.append("")
    if not brief.buy_picks:
        lines.append("今日無符合門檻之候選標的。")
    else:
        for idx, p in enumerate(brief.buy_picks, start=1):
            lines.append(f"### 🎯 {idx}. {p.get('code')} {p.get('name')}（綜合評分：{p.get('total_score', 'N/A')}/100）")
            lines.append("- **為什麼買**：")
            for wb in p.get("why_buy") or []:
                lines.append(f"  - {wb}")
            lines.append("- **看到的關鍵重點**：")
            for kp in p.get("key_points") or []:
                lines.append(f"  - {kp}")
            lines.append(f"- **觀察買進區間**：{p.get('watch_entry_zone', 'N/A')}")
            lines.append(f"- **失效／停損參考**：{p.get('invalidation_level', 'N/A')}")
            lines.append("- **風險提示**：")
            for rk in p.get("risks") or []:
                lines.append(f"  - {rk}")
            lines.append("")

    lines.append("## 4. 重點催化與市場風險")
    for item in brief.catalysts_and_risks:
        lines.append(f"- {item}")

    lines.append("")
    lines.append("---")
    lines.append(f"*{brief.disclaimer}*")
    return "\n".join(lines)


def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""))


def format_html_dashboard(brief: DailyBrief, chart_paths: list[Path] | None = None) -> str:
    """Render a clean, self-contained HTML dashboard suitable for GitHub Pages or browser viewing."""
    m = brief.bundle.macro
    chart_imgs: list[str] = []
    for idx, p in enumerate(chart_paths or [], start=1):
        try:
            b64 = base64.b64encode(Path(p).read_bytes()).decode("ascii")
            title = "圖 1：大盤戰情與持股防守刻度" if idx == 1 else "圖 2：持股 K 線均線與買進評分圖"
            chart_imgs.append(
                f"<div class='chart-card'><div class='chart-cap'>{_esc(title)}</div>"
                f"<img src='data:image/png;base64,{b64}' alt='{_esc(title)}' /></div>"
            )
        except Exception:
            continue
    charts_section = (
        f"<h3 class='sec'>📈 視覺化戰情與 K 線圖表</h3><div class='chart-grid'>{''.join(chart_imgs)}</div>"
        if chart_imgs
        else ""
    )

    holdings_cards = []
    for h in brief.holdings_briefs:
        action = str(h.get("action", ""))
        badge_cls = (
            "badge-sell" if "賣出" in action
            else "badge-trim" if "減碼" in action
            else "badge-watch" if "警戒" in action
            else "badge-hold"
        )
        pnl = h.get("unrealized_pnl_pct")
        val_twd = h.get("position_value_twd")
        if pnl is not None:
            pnl_html = f"<span class='pnl'>{fmt_signed(pnl, 2, '%')}</span>"
        elif val_twd is not None:
            pnl_html = f"<span class='pnl'>約 NT${val_twd:,.0f}</span>"
        else:
            pnl_html = ""
        kp_li = "".join(f"<li>{_esc(x)}</li>" for x in (h.get("key_points") or []))
        ben_li = "".join(f"<li>{_esc(x)}</li>" for x in (h.get("sell_benefits") or []))
        holdings_cards.append(
            f"""
            <div class="card">
              <div class="card-head">
                <div><strong>{_esc(h.get('code'))} {_esc(h.get('name'))}</strong> {pnl_html}</div>
                <span class="badge {badge_cls}">{_esc(action)}</span>
              </div>
              <div class="section-label">看到什麼重點</div>
              <ul>{kp_li}</ul>
              <div class="section-label">為什麼賣 / 賣出評估</div>
              <p>{_esc(h.get('why_sell', ''))}</p>
              <div class="section-label">賣出的具體好處</div>
              <ul class="benefit-list">{ben_li}</ul>
              <div class="defense-box"><strong>防守 / 續抱：</strong>{_esc(h.get('hold_and_defense', ''))}</div>
            </div>
            """
        )

    buy_cards = []
    for p in brief.buy_picks:
        score = float(p.get("total_score") or 0)
        wb_li = "".join(f"<li>{_esc(x)}</li>" for x in (p.get("why_buy") or []))
        kp_li = "".join(f"<li>{_esc(x)}</li>" for x in (p.get("key_points") or []))
        rk_li = "".join(f"<li>{_esc(x)}</li>" for x in (p.get("risks") or []))
        buy_cards.append(
            f"""
            <div class="card">
              <div class="card-head">
                <div><strong>{_esc(p.get('code'))} {_esc(p.get('name'))}</strong></div>
                <span class="badge badge-buy">評分 {score:.1f}/100</span>
              </div>
              <div class="score-bar"><div class="score-fill" style="width:{min(100, max(0, score)):.0f}%"></div></div>
              <div class="section-label">為什麼買</div>
              <ul>{wb_li}</ul>
              <div class="section-label">關鍵亮點</div>
              <ul>{kp_li}</ul>
              <div class="trade-grid">
                <div><span>觀察區間</span><strong>{_esc(p.get('watch_entry_zone', 'N/A'))}</strong></div>
                <div><span>失效停損</span><strong>{_esc(p.get('invalidation_level', 'N/A'))}</strong></div>
              </div>
              <div class="section-label">風險提示</div>
              <ul class="risk-list">{rk_li}</ul>
            </div>
            """
        )

    cat_li = "".join(f"<li>{_esc(x)}</li>" for x in brief.catalysts_and_risks)

    return f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>台股 AI 每日投資簡報 ({_esc(brief.market_date)})</title>
  <style>
    :root {{
      --bg: #0f172a; --panel: #1e293b; --border: #334155; --text: #f1f5f9;
      --muted: #94a3b8; --accent: #38bdf8; --green: #22c55e; --red: #ef4444;
      --orange: #f97316; --yellow: #eab308;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Noto Sans TC", "Segoe UI", sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.6;
    }}
    .wrap {{ max-width: 1080px; margin: 0 auto; padding: 24px 16px 48px; }}
    header {{ border-bottom: 1px solid var(--border); padding-bottom: 16px; margin-bottom: 24px; }}
    h1 {{ margin: 0 0 6px; font-size: 1.6rem; }}
    .meta {{ color: var(--muted); font-size: 0.88rem; }}
    .headline-box {{
      background: linear-gradient(135deg, #1e293b, #0f2942);
      border: 1px solid #2563eb55; border-radius: 12px; padding: 18px 20px; margin-bottom: 24px;
    }}
    .headline-box h2 {{ margin: 0 0 8px; font-size: 1.15rem; color: var(--accent); }}
    .kpi-grid {{
      display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
      gap: 12px; margin: 16px 0 28px;
    }}
    .kpi {{ background: var(--panel); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; }}
    .kpi span {{ display: block; color: var(--muted); font-size: 0.8rem; }}
    .kpi strong {{ font-size: 1.1rem; }}
    h3.sec {{ margin: 28px 0 12px; font-size: 1.2rem; border-left: 4px solid var(--accent); padding-left: 10px; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 16px; }}
    .card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 16px 18px; }}
    .card-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 10px; }}
    .pnl {{ font-size: 0.85rem; color: var(--accent); margin-left: 6px; }}
    .badge {{ padding: 3px 10px; border-radius: 999px; font-size: 0.8rem; font-weight: 700; }}
    .badge-sell {{ background: #ef444425; color: #fca5a5; border: 1px solid #ef444466; }}
    .badge-trim {{ background: #f9731625; color: #fdba74; border: 1px solid #f9731666; }}
    .badge-watch {{ background: #eab30825; color: #fde047; border: 1px solid #eab30866; }}
    .badge-hold {{ background: #22c55e25; color: #86efac; border: 1px solid #22c55e66; }}
    .badge-buy {{ background: #38bdf825; color: #7dd3fc; border: 1px solid #38bdf866; }}
    .section-label {{ font-size: 0.82rem; font-weight: 700; color: var(--accent); margin: 10px 0 4px; }}
    ul {{ margin: 4px 0 8px 18px; padding: 0; font-size: 0.92rem; }}
    p {{ margin: 4px 0 8px; font-size: 0.92rem; }}
    .defense-box {{ background: #0f172a; border-radius: 8px; padding: 10px 12px; font-size: 0.88rem; margin-top: 10px; }}
    .score-bar {{ height: 7px; background: #0f172a; border-radius: 99px; overflow: hidden; margin-bottom: 8px; }}
    .score-fill {{ height: 100%; background: linear-gradient(90deg, #38bdf8, #22c55e); }}
    .trade-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 8px; margin: 10px 0; }}
    .trade-grid > div {{ background: #0f172a; padding: 8px 10px; border-radius: 8px; font-size: 0.85rem; }}
    .trade-grid span {{ display: block; color: var(--muted); font-size: 0.75rem; }}
    .risk-list {{ color: #fca5a5; }}
    .benefit-list {{ color: #bbf7d0; }}
    .chart-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; margin-bottom: 12px; }}
    .chart-card {{ background: var(--panel); border: 1px solid var(--border); border-radius: 12px; padding: 12px; }}
    .chart-card img {{ width: 100%; height: auto; border-radius: 8px; display: block; }}
    .chart-cap {{ font-size: 0.85rem; color: var(--accent); font-weight: 700; margin-bottom: 8px; }}
    footer {{ margin-top: 32px; padding-top: 16px; border-top: 1px solid var(--border); color: var(--muted); font-size: 0.82rem; }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>📊 台股 AI 每日投資簡報</h1>
      <div class="meta">市場日期：{_esc(brief.market_date)} ｜ 產出時間：{_esc(brief.generated_at)} ｜ 分析引擎：{_esc(brief.llm_provider_used)}</div>
    </header>

    <div class="headline-box">
      <h2>{_esc(brief.market_headline)}</h2>
      <p style="white-space:pre-line;">{_esc(brief.market_summary)}</p>
      <p><strong>今日建議操作水位：</strong>{_esc(brief.action_plan_today)}</p>
    </div>

    <div class="kpi-grid">
      <div class="kpi"><span>加權指數 TAIEX</span><strong>{_esc(fmt_num(m.taiex_close))} ({_esc(fmt_signed(m.taiex_change_pct, 2, '%'))})</strong></div>
      <div class="kpi"><span>櫃買指數 TPEx</span><strong>{_esc(fmt_num(m.tpex_close))} ({_esc(fmt_signed(m.tpex_change_pct, 2, '%'))})</strong></div>
      <div class="kpi"><span>費城半導體 / 台積電 ADR</span><strong>{_esc(fmt_signed(m.sox_change_pct, 2, '%'))} / {_esc(fmt_signed(m.tsm_adr_change_pct, 2, '%'))}</strong></div>
      <div class="kpi"><span>三大法人合計買賣超</span><strong>{_esc(fmt_signed(m.total_inst_market_net_bil, 1, ' 億'))}</strong></div>
      <div class="kpi"><span>美元 / 台幣匯率</span><strong>{_esc(fmt_num(m.usd_twd, 2))}</strong></div>
    </div>

    {charts_section}

    <h3 class="sec">💼 持股診斷：要不要賣？為什麼賣？賣的好處？</h3>
    <div class="cards">
      {"".join(holdings_cards) if holdings_cards else "<div class='card'>目前未設定持股。</div>"}
    </div>

    <h3 class="sec">🎯 精選買進觀察：可以買什麼？為什麼買？</h3>
    <div class="cards">
      {"".join(buy_cards) if buy_cards else "<div class='card'>今日無符合多因子門檻之候選標的。</div>"}
    </div>

    <h3 class="sec">📰 關鍵催化與風險提醒</h3>
    <div class="card"><ul>{cat_li}</ul></div>

    <footer>⚠️ {_esc(brief.disclaimer)}</footer>
  </div>
</body>
</html>
"""
