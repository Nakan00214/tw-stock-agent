"""High-DPI mobile-first visual PNG dashboard & technical chart renderer."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

# Ensure headless matplotlib rendering before pyplot import
os.environ.setdefault("MPLCONFIGDIR", "/tmp/matplotlib-cache")

import matplotlib

matplotlib.use("Agg")

import matplotlib.font_manager as fm
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

from tw_stock_agent.models import CandidatePick, DailyBrief, HoldingVerdict
from tw_stock_agent.utils.parsing import fmt_num, fmt_signed

# Dark fintech palette with Taiwan convention (Red = Up/Buy/Gain, Green = Down/Sell/Loss)
BG_CANVAS = "#0B1120"
BG_CARD = "#131C31"
BG_INNER = "#0F172A"
BORDER_COLOR = "#24324D"
ACCENT_BLUE = "#38BDF8"
ACCENT_VIOLET = "#A78BFA"
ACCENT_GOLD = "#FBBF24"
ACCENT_AMBER = "#F59E0B"
TW_UP = "#F43F5E"      # Coral red for gains / net buy / bullish
TW_DOWN = "#10B981"    # Emerald green for losses / net sell / bearish
TEXT_PRIMARY = "#F1F5F9"
TEXT_MUTED = "#94A3B8"


def _configure_cjk_font() -> str:
    """Register and select an available Traditional Chinese font cleanly."""
    candidates = [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/arphic/uming.ttc",
    ]
    loaded_names: list[str] = []
    for path_str in candidates:
        p = Path(path_str)
        if p.exists():
            try:
                fm.fontManager.addfont(str(p))
                prop = fm.FontProperties(fname=str(p))
                name = prop.get_name()
                if name and name not in loaded_names:
                    loaded_names.append(name)
            except Exception:
                continue

    fallback_families = loaded_names + [
        "Noto Sans CJK TC",
        "Noto Sans CJK JP",
        "WenQuanYi Zen Hei",
        "Microsoft JhengHei",
        "PingFang TC",
        "DejaVu Sans",
    ]
    plt.rcParams["font.sans-serif"] = fallback_families
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["text.parse_math"] = False
    return fallback_families[0]


def _wrap_cjk(text: str, max_units: float = 38.0, max_lines: int = 3) -> str:
    """Wrap mixed Chinese/ASCII text accurately by visual character width."""
    clean = " ".join((text or "").split())
    if not clean:
        return ""
    lines: list[str] = []
    cur: list[str] = []
    width = 0.0
    for ch in clean:
        w = 0.56 if ord(ch) < 128 else 1.0
        if width + w > max_units and cur:
            lines.append("".join(cur).strip())
            if len(lines) >= max_lines:
                lines[-1] = lines[-1][:-1] + "…" if len(lines[-1]) > 1 else lines[-1]
                return "\n".join(lines)
            cur = [ch]
            width = w
        else:
            cur.append(ch)
            width += w
    if cur and len(lines) < max_lines:
        lines.append("".join(cur).strip())
    return "\n".join(lines)


def _draw_box(
    ax: plt.Axes,
    x: float,
    y: float,
    w: float,
    h: float,
    facecolor: str = BG_CARD,
    edgecolor: str = BORDER_COLOR,
    lw: float = 1.0,
    radius: float = 0.015,
    alpha: float = 1.0,
    zorder: int = 1,
) -> FancyBboxPatch:
    patch = FancyBboxPatch(
        (x, y),
        w,
        h,
        boxstyle=f"round,pad=0,rounding_size={radius}",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=lw,
        alpha=alpha,
        transform=ax.transAxes,
        zorder=zorder,
    )
    ax.add_patch(patch)
    return patch


def _action_style(action: str) -> tuple[str, str, str]:
    """Return (label, fg_color, bg_color) without emoji boxes."""
    if "賣出" in action:
        return "建議賣出", "#FCA5A5", "#450A0A"
    if "減碼" in action:
        return "分批減碼", "#FDBA74", "#431407"
    if "警戒" in action:
        return "觀察警戒", "#FDE047", "#422006"
    return "續抱觀察", "#86EFAC", "#052E16"


def _tw_color(val: float | None, neutral: str = TEXT_PRIMARY) -> str:
    if val is None:
        return neutral
    if val > 0:
        return TW_UP
    if val < 0:
        return TW_DOWN
    return neutral


def _parse_first_price(zone_text: str) -> tuple[float | None, float | None]:
    """Extract numeric range boundaries from watch_entry_zone text if present."""
    import re

    cleaned = (zone_text or "").replace(",", "")
    nums = re.findall(r"\d+(?:\.\d+)?", cleaned)
    vals = [float(x) for x in nums]
    if len(vals) >= 2:
        lo, hi = min(vals[0], vals[1]), max(vals[0], vals[1])
        return lo, hi
    if len(vals) == 1:
        return vals[0], vals[0]
    return None, None


def _draw_mini_price_chart(
    ax: plt.Axes,
    bars: list[dict[str, Any]],
    cost_price: float | None = None,
    defense_price: float | None = None,
    entry_zone: tuple[float | None, float | None] = (None, None),
    title: str = "",
) -> None:
    ax.set_facecolor(BG_INNER)
    for spine in ax.spines.values():
        spine.set_color(BORDER_COLOR)
        spine.set_linewidth(0.8)

    if not bars:
        ax.text(0.5, 0.5, "尚無歷史走勢資料", color=TEXT_MUTED, ha="center", va="center", fontsize=8.5, transform=ax.transAxes)
        ax.set_xticks([])
        ax.set_yticks([])
        if title:
            ax.set_title(title, color=TEXT_PRIMARY, fontsize=8.8, loc="left", pad=4, fontweight="bold")
        return

    recent = bars[-35:]
    xs = list(range(len(recent)))
    closes = [float(b["close"]) for b in recent]
    opens = [float(b.get("open", b["close"])) for b in recent]
    highs = [float(b.get("high", b["close"])) for b in recent]
    lows = [float(b.get("low", b["close"])) for b in recent]

    # Rolling MA5 and MA20 using available bars (slice from full bars so MA20 starts clean)
    full_closes = [float(b["close"]) for b in bars]
    offset = len(bars) - len(recent)
    ma5: list[float] = []
    ma20: list[float] = []
    for idx in range(len(recent)):
        full_i = offset + idx
        w5 = full_closes[max(0, full_i - 4) : full_i + 1]
        w20 = full_closes[max(0, full_i - 19) : full_i + 1]
        ma5.append(sum(w5) / len(w5))
        ma20.append(sum(w20) / len(w20))

    # Draw subtle candlesticks / OHLC wicks
    for i, (o, h, l, c) in enumerate(zip(opens, highs, lows, closes)):
        col = TW_UP if c >= o else TW_DOWN
        ax.vlines(i, l, h, color=col, linewidth=0.9, alpha=0.85, zorder=2)
        body_lo = min(o, c)
        body_h = max(abs(c - o), c * 0.002)
        ax.bar(i, body_h, bottom=body_lo, width=0.55, color=col, alpha=0.85, zorder=3)

    ax.plot(xs, ma5, color=ACCENT_VIOLET, linewidth=1.1, label="MA5", zorder=4)
    ax.plot(xs, ma20, color=ACCENT_BLUE, linewidth=1.3, label="MA20", zorder=4)

    all_y = list(highs) + list(lows) + ma20
    if cost_price and cost_price > 0:
        ax.axhline(cost_price, color=ACCENT_GOLD, linestyle="--", linewidth=1.0, alpha=0.9, zorder=3)
        all_y.append(cost_price)
    if defense_price and defense_price > 0:
        ax.axhline(defense_price, color=TW_UP, linestyle=":", linewidth=1.1, alpha=0.9, zorder=3)
        all_y.append(defense_price)
    e_lo, e_hi = entry_zone
    if e_lo is not None and e_hi is not None and e_hi > 0:
        if e_hi == e_lo:
            ax.axhline(e_lo, color=TW_DOWN, linestyle="--", linewidth=0.9, alpha=0.75)
        else:
            ax.axhspan(e_lo, e_hi, color="#10B981", alpha=0.12, zorder=1)
        all_y.extend([e_lo, e_hi])

    ymin, ymax = min(all_y), max(all_y)
    pad = max((ymax - ymin) * 0.14, closes[-1] * 0.015)
    ax.set_ylim(ymin - pad, ymax + pad)
    ax.set_xlim(-0.8, len(recent) + 0.8)

    # Current price dot & compact label
    last_c = closes[-1]
    ax.scatter([xs[-1]], [last_c], color="#FFFFFF", s=16, zorder=6)
    ax.text(
        0.02,
        0.93,
        f"現價 {last_c:.2f}  MA20 {ma20[-1]:.2f}",
        transform=ax.transAxes,
        fontsize=7.3,
        color=TEXT_PRIMARY,
        va="top",
        bbox={"facecolor": "#0B1120", "edgecolor": BORDER_COLOR, "boxstyle": "round,pad=0.22", "alpha": 0.85},
        zorder=7,
    )

    if len(recent) >= 4:
        tick_idx = [0, len(recent) // 2, len(recent) - 1]
        ax.set_xticks(tick_idx)
        ax.set_xticklabels([recent[i]["date"][5:] for i in tick_idx], fontsize=6.8, color=TEXT_MUTED)
    else:
        ax.set_xticks([])
    ax.tick_params(axis="y", labelsize=6.8, colors=TEXT_MUTED, length=2)
    ax.yaxis.tick_right()
    ax.grid(axis="y", color="#1E293B", linestyle="-", linewidth=0.5, alpha=0.7)
    if title:
        ax.set_title(title, color=TEXT_PRIMARY, fontsize=8.8, loc="left", pad=4, fontweight="bold")


def render_overview_card(brief: DailyBrief, output_path: Path) -> Path:
    """Render Card 1: Market KPIs, TAIEX curve, Three Institutional Flows, and Holdings Price Gauges."""
    _configure_cjk_font()
    m = brief.bundle.macro
    holdings_list = brief.holdings_briefs or []
    verdict_map = {v.position.code: v for v in brief.bundle.holdings}

    n_hold = max(1, len(holdings_list))
    fig_h = 5.4 + n_hold * 1.48
    fig = plt.figure(figsize=(6.0, fig_h), dpi=180, facecolor=BG_CANVAS)

    # Full-canvas overlay axis for crisp cards & text layout
    bg_ax = fig.add_axes([0, 0, 1, 1], facecolor=BG_CANVAS)
    bg_ax.set_xlim(0, 1)
    bg_ax.set_ylim(0, 1)
    bg_ax.axis("off")

    def y_norm(inches_from_top: float) -> float:
        return 1.0 - (inches_from_top / fig_h)

    def h_norm(inches_h: float) -> float:
        return inches_h / fig_h

    # --- 1. Header Banner ---
    mode_tag = "盤前開盤戰情" if brief.bundle.mode == "pre_market" else "盤後完整戰情"
    bg_ax.text(0.04, y_norm(0.26), f"台美股 AI {mode_tag}", color=TEXT_PRIMARY, fontsize=14.0, fontweight="bold", va="top")
    bg_ax.text(
        0.04,
        y_norm(0.55),
        f"資料日 {brief.market_date}  |  引擎 {brief.llm_provider_used}",
        color=TEXT_MUTED,
        fontsize=7.8,
        va="top",
    )
    _draw_box(bg_ax, 0.57, y_norm(0.49), 0.39, h_norm(0.30), facecolor="#172554", edgecolor="#3B82F6", lw=1.0, radius=0.012)
    bg_ax.text(
        0.765,
        y_norm(0.34),
        f"建議水位: {m.suggested_exposure.split('（')[0]}",
        color="#93C5FD",
        fontsize=8.2,
        fontweight="bold",
        ha="center",
        va="center",
    )

    # Market headline box
    _draw_box(bg_ax, 0.04, y_norm(1.36), 0.92, h_norm(0.60), facecolor="#13233F", edgecolor="#2563EB", lw=1.0, radius=0.014)
    bg_ax.text(
        0.06,
        y_norm(0.84),
        _wrap_cjk(brief.market_headline, max_units=40.0, max_lines=1),
        color=ACCENT_BLUE,
        fontsize=9.2,
        fontweight="bold",
        va="top",
    )
    bg_ax.text(
        0.06,
        y_norm(1.06),
        _wrap_cjk(brief.action_plan_today or brief.market_summary, max_units=45.0, max_lines=2),
        color=TEXT_PRIMARY,
        fontsize=7.8,
        va="top",
        linespacing=1.3,
    )

    # --- 2. Macro KPI Strip (2x3 Grid) ---
    vix_col = (
        ACCENT_BLUE if (m.vix_close is not None and m.vix_close < 18)
        else (ACCENT_AMBER if (m.vix_close is not None and m.vix_close < 24) else TW_UP)
    )
    kpis = [
        ("加權指數 TAIEX", fmt_num(m.taiex_close, 1), fmt_signed(m.taiex_change_pct, 2, "%"), m.taiex_change_pct, None),
        ("櫃買指數 TPEx", fmt_num(m.tpex_close, 1), fmt_signed(m.tpex_change_pct, 2, "%"), m.tpex_change_pct, None),
        ("費半 / 那指", f"SOX {fmt_signed(m.sox_change_pct, 1, '%')}", f"IXIC {fmt_signed(m.nasdaq_change_pct, 1, '%')}", m.sox_change_pct, None),
        ("台積電 ADR", f"${fmt_num(m.tsm_adr_price, 2)}", fmt_signed(m.tsm_adr_change_pct, 2, "%"), m.tsm_adr_change_pct, None),
        ("美元 / 台幣", fmt_num(m.usd_twd, 2), "匯率基準", None, None),
        ("VIX 恐慌指標", fmt_num(m.vix_close, 2), "低波穩定" if (m.vix_close or 0) < 18 else ("波動升溫" if (m.vix_close or 0) < 24 else "高波警戒"), None, vix_col),
    ]
    tile_w = 0.293
    tile_h = h_norm(0.56)
    for idx, (label, val_txt, sub_txt, num_val, forced_col) in enumerate(kpis):
        col = idx % 3
        row = idx // 3
        tx = 0.04 + col * 0.313
        ty = y_norm(2.08 + row * 0.64)
        _draw_box(bg_ax, tx, ty, tile_w, tile_h, facecolor=BG_CARD, edgecolor=BORDER_COLOR, lw=0.9, radius=0.012)
        bg_ax.text(tx + 0.015, ty + tile_h * 0.78, label, color=TEXT_MUTED, fontsize=7.3, va="center")
        val_color = forced_col if forced_col else (_tw_color(num_val) if idx != 2 else TEXT_PRIMARY)
        bg_ax.text(
            tx + 0.015,
            ty + tile_h * 0.38,
            val_txt,
            color=val_color,
            fontsize=10.2,
            fontweight="bold",
            va="center",
        )
        bg_ax.text(
            tx + tile_w - 0.015,
            ty + tile_h * 0.25,
            sub_txt,
            color=_tw_color(num_val) if idx in (0, 1, 2, 3) else TEXT_MUTED,
            fontsize=7.3,
            ha="right",
            va="center",
        )

    # --- 3. Mid Charts: TAIEX 30d Curve (left) + Three Institutional Flows (right) ---
    mid_bottom = y_norm(4.56)
    mid_top = y_norm(2.90)
    mid_h = mid_top - mid_bottom
    _draw_box(bg_ax, 0.04, mid_bottom, 0.45, mid_h, facecolor=BG_CARD, edgecolor=BORDER_COLOR, lw=0.9, radius=0.014)
    _draw_box(bg_ax, 0.51, mid_bottom, 0.45, mid_h, facecolor=BG_CARD, edgecolor=BORDER_COLOR, lw=0.9, radius=0.014)

    # TAIEX subplot
    ax_taiex = fig.add_axes([0.08, mid_bottom + 0.025, 0.385, mid_h - 0.065])
    _draw_mini_price_chart(ax_taiex, m.taiex_history or [], title="加權指數近35日走勢")

    # Institutional net buy/sell horizontal bar chart
    ax_inst = fig.add_axes([0.595, mid_bottom + 0.028, 0.34, mid_h - 0.068], facecolor=BG_INNER)
    for sp in ax_inst.spines.values():
        sp.set_color(BORDER_COLOR)
        sp.set_linewidth(0.8)
    inst_labels = ["自營商", "投信", "外資", "合計"]
    inst_vals = [
        m.dealer_market_net_bil or 0.0,
        m.trust_market_net_bil or 0.0,
        m.foreign_market_net_bil or 0.0,
        m.total_inst_market_net_bil or 0.0,
    ]
    bar_colors = [TW_UP if v >= 0 else TW_DOWN for v in inst_vals]
    bars = ax_inst.barh(inst_labels, inst_vals, color=bar_colors, height=0.52, alpha=0.9)
    ax_inst.axvline(0, color=TEXT_MUTED, linewidth=0.8)
    max_abs = max([abs(v) for v in inst_vals] + [50.0])
    ax_inst.set_xlim(-max_abs * 1.85, max_abs * 1.85)
    ax_inst.tick_params(axis="x", labelsize=6.8, colors=TEXT_MUTED)
    ax_inst.tick_params(axis="y", labelsize=8.0, colors=TEXT_PRIMARY)
    ax_inst.set_title("三大法人買賣超 (億元)", color=TEXT_PRIMARY, fontsize=8.8, loc="left", pad=4, fontweight="bold")
    for bar, v in zip(bars, inst_vals):
        ha = "left" if v >= 0 else "right"
        offset = max_abs * 0.07 if v >= 0 else -max_abs * 0.07
        ax_inst.text(
            v + offset,
            bar.get_y() + bar.get_height() / 2,
            f"{v:+.1f}",
            color=TW_UP if v >= 0 else TW_DOWN,
            fontsize=7.3,
            fontweight="bold",
            ha=ha,
            va="center",
        )

    # --- 4. Personal Holdings Cards with Visual Price Gauge ---
    sec_title_y = y_norm(4.82)
    bg_ax.text(0.04, sec_title_y, "個人持股診斷與防守刻度尺", color=ACCENT_BLUE, fontsize=10.5, fontweight="bold", va="center")

    if not holdings_list:
        _draw_box(bg_ax, 0.04, y_norm(6.20), 0.92, h_norm(1.10), facecolor=BG_CARD, edgecolor=BORDER_COLOR)
        bg_ax.text(0.5, y_norm(5.65), "尚未於 config/portfolio.yaml 設定持股", color=TEXT_MUTED, fontsize=9.5, ha="center", va="center")
    else:
        for i, hb in enumerate(holdings_list):
            code = str(hb.get("code", ""))
            v: HoldingVerdict | None = verdict_map.get(code)
            card_top_in = 5.04 + i * 1.44
            card_h_in = 1.32
            cy = y_norm(card_top_in + card_h_in)
            ch = h_norm(card_h_in)
            _draw_box(bg_ax, 0.04, cy, 0.92, ch, facecolor=BG_CARD, edgecolor=BORDER_COLOR, lw=1.0, radius=0.014)

            name = str(hb.get("name", ""))
            action = str(hb.get("action", "續抱"))
            act_lbl, act_fg, act_bg = _action_style(action)
            shares_txt = f"{v.position.shares:g}股" if v else ""
            val_twd = hb.get("position_value_twd")
            val_txt = f"市值 NT${val_twd:,.0f}" if val_twd is not None else ""

            title_txt = _wrap_cjk(f"{code}  {name}", max_units=21.5, max_lines=1)
            bg_ax.text(0.06, cy + ch * 0.86, title_txt, color=TEXT_PRIMARY, fontsize=10.0, fontweight="bold", va="center")

            # Action badge pill
            _draw_box(bg_ax, 0.76, cy + ch * 0.77, 0.18, ch * 0.18, facecolor=act_bg, edgecolor=act_fg, lw=0.9, radius=0.01)
            bg_ax.text(0.85, cy + ch * 0.86, act_lbl, color=act_fg, fontsize=7.8, fontweight="bold", ha="center", va="center")

            # P&L row (Current price + Shares + NT$ Value on left, Total Return on right)
            pnl = hb.get("unrealized_pnl_pct")
            div_pnl = hb.get("total_return_with_div_pct")
            close_p = v.quote.close if (v and v.quote) else None
            curr_sym = "US$" if (v and v.currency == "USD") else "NT$"
            price_str = f"現價 {curr_sym}{fmt_num(close_p, 2)}" if close_p is not None else ""
            meta_parts = [p for p in [price_str, shares_txt, val_txt] if p]
            pnl_str = f"含息 {fmt_signed(div_pnl, 1, '%')} (不含息 {fmt_signed(pnl, 1, '%')})" if div_pnl is not None else (f"損益 {fmt_signed(pnl, 1, '%')}" if pnl is not None else "")
            bg_ax.text(0.06, cy + ch * 0.67, "  |  ".join(meta_parts), color=TEXT_PRIMARY, fontsize=8.0, va="center")
            bg_ax.text(0.94, cy + ch * 0.67, pnl_str, color=_tw_color(div_pnl if div_pnl is not None else pnl), fontsize=8.2, fontweight="bold", ha="right", va="center")

            # Price visual gauge ruler: [Defense Price] ---- [Avg Cost] ---- [Current Price]
            cost_p = v.position.avg_cost if v else None
            def_p = v.defense_price if v else None
            ref_points = [(lbl, val, col) for lbl, val, col in [("防守", def_p, TW_UP), ("成本", cost_p, ACCENT_GOLD), ("現價", close_p, ACCENT_BLUE)] if val is not None and val > 0]
            ref_points.sort(key=lambda pt: pt[1])
            bar_x0, bar_w = 0.08, 0.84
            bar_y = cy + ch * 0.43
            bg_ax.plot([bar_x0, bar_x0 + bar_w], [bar_y, bar_y], color="#334155", linewidth=3.5, solid_capstyle="round", zorder=2)
            if len(ref_points) >= 2:
                vals_only = [pt[1] for pt in ref_points]
                p_min = min(vals_only) * 0.985
                p_max = max(vals_only) * 1.015
                span = max(p_max - p_min, 1e-6)
                for idx_p, (lbl, val, col) in enumerate(ref_points):
                    px = bar_x0 + ((val - p_min) / span) * bar_w
                    bg_ax.scatter([px], [bar_y], color=col, s=36, edgecolor="#0B1120", linewidth=0.8, zorder=5)
                    y_off = 0.095 if idx_p % 2 == 0 else -0.105
                    tx_lbl = max(bar_x0 + 0.04, min(bar_x0 + bar_w - 0.04, px))
                    bg_ax.text(tx_lbl, bar_y + ch * y_off, f"{lbl} {val:.2f}", color=col, fontsize=7.0, fontweight="bold", ha="center", va="center")
            elif len(ref_points) == 1:
                lbl, val, col = ref_points[0]
                bg_ax.scatter([bar_x0 + bar_w * 0.5], [bar_y], color=col, s=36, zorder=5)
                bg_ax.text(bar_x0 + bar_w * 0.5, bar_y + ch * 0.10, f"{lbl} {val:.2f}", color=col, fontsize=7.2, ha="center", va="center")

            # Bottom summary line (Why sell / Benefit / Key point)
            benefits = hb.get("sell_benefits") or []
            kps = hb.get("key_points") or []
            note_txt = ""
            if benefits and kps:
                note_txt = f"重點: {kps[0]}  |  減碼/賣出好處: {benefits[0]}"
            elif kps:
                note_txt = f"重點: {kps[0]}"
            bg_ax.text(
                0.06,
                cy + ch * 0.21,
                _wrap_cjk(note_txt, max_units=45.0, max_lines=2),
                color=TEXT_MUTED,
                fontsize=7.3,
                va="top",
                linespacing=1.25,
            )

    # Footer
    bg_ax.text(
        0.5,
        y_norm(fig_h - 0.14),
        "台股下單參考：整股 08:30–13:30｜盤中零股 09:00–13:30｜盤後定價/零股 14:30 撮合（研究輔助，非投資建議）",
        color=TEXT_MUTED,
        fontsize=6.8,
        ha="center",
        va="center",
    )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=180, facecolor=BG_CANVAS)
    plt.close(fig)
    return output_path


def render_charts_card(brief: DailyBrief, output_path: Path) -> Path:
    """Render Card 2: Holdings 35-day K/MA charts + Buy Candidates Score Breakdown & Mini Charts."""
    _configure_cjk_font()
    holdings = brief.bundle.holdings or []
    hold_brief_map = {str(h.get("code", "")): h for h in (brief.holdings_briefs or [])}
    candidates = brief.bundle.candidates or []
    buy_brief_map = {str(p.get("code", "")): p for p in (brief.buy_picks or [])}

    n_hold = max(1, len(holdings))
    n_buy = max(1, len(candidates))
    # Height adapts dynamically so nothing gets cramped
    fig_h = 1.05 + n_hold * 1.68 + 1.45 + n_buy * 1.54 + 0.35
    fig = plt.figure(figsize=(6.0, fig_h), dpi=180, facecolor=BG_CANVAS)

    bg_ax = fig.add_axes([0, 0, 1, 1], facecolor=BG_CANVAS)
    bg_ax.set_xlim(0, 1)
    bg_ax.set_ylim(0, 1)
    bg_ax.axis("off")

    def y_norm(inches_from_top: float) -> float:
        return 1.0 - (inches_from_top / fig_h)

    def h_norm(inches_h: float) -> float:
        return inches_h / fig_h

    # Header
    bg_ax.text(0.04, y_norm(0.24), "技術走勢圖表與買進評分雷達", color=TEXT_PRIMARY, fontsize=13.5, fontweight="bold", va="top")
    bg_ax.text(
        0.04,
        y_norm(0.52),
        "紫線 MA5  |  藍線 MA20  |  黃虛線 成本價  |  紅點線 防守停損線",
        color=TEXT_MUTED,
        fontsize=7.6,
        va="top",
    )

    # --- Section A: Holdings Technical Charts ---
    cursor_in = 0.80
    bg_ax.text(0.04, y_norm(cursor_in), "1. 持股近 35 日 K 線與均線攻防", color=ACCENT_BLUE, fontsize=10.2, fontweight="bold", va="center")
    cursor_in += 0.22

    if not holdings:
        _draw_box(bg_ax, 0.04, y_norm(cursor_in + 1.2), 0.92, h_norm(1.2), facecolor=BG_CARD)
        bg_ax.text(0.5, y_norm(cursor_in + 0.6), "目前無持有標的", color=TEXT_MUTED, ha="center", va="center", fontsize=9.0)
        cursor_in += 1.4
    else:
        for v in holdings:
            card_h_in = 1.52
            cy = y_norm(cursor_in + card_h_in)
            ch = h_norm(card_h_in)
            _draw_box(bg_ax, 0.04, cy, 0.92, ch, facecolor=BG_CARD, edgecolor=BORDER_COLOR, lw=0.9, radius=0.014)

            # Left 56%: candlestick + MA5 + MA20 chart
            ax_c = fig.add_axes([0.075, cy + ch * 0.14, 0.49, ch * 0.72])
            _draw_mini_price_chart(
                ax_c,
                v.price_history,
                cost_price=v.position.avg_cost,
                defense_price=v.defense_price,
                title=f"{v.position.code} {v.position.name}",
            )

            # Right 38%: Technical diagnostics & decision summary
            hb = hold_brief_map.get(v.position.code, {})
            act_lbl, act_fg, act_bg = _action_style(str(hb.get("action", v.action)))
            _draw_box(bg_ax, 0.61, cy + ch * 0.74, 0.16, ch * 0.16, facecolor=act_bg, edgecolor=act_fg, lw=0.9, radius=0.01)
            bg_ax.text(0.69, cy + ch * 0.82, act_lbl, color=act_fg, fontsize=7.5, fontweight="bold", ha="center", va="center")

            tech = v.technicals
            rsi_txt = f"RSI {fmt_num(tech.rsi14, 1)}" if tech and tech.rsi14 is not None else "RSI N/A"
            bias_txt = f"乖離 {fmt_signed(tech.ma20_bias_pct, 1, '%')}" if tech and tech.ma20_bias_pct is not None else ""
            bg_ax.text(0.79, cy + ch * 0.82, f"{rsi_txt}  {bias_txt}", color=TEXT_PRIMARY, fontsize=7.3, va="center")
            bg_ax.text(0.61, cy + ch * 0.63, f"型態：{tech.trend_label if tech else '資料不足'}", color=ACCENT_BLUE, fontsize=7.6, fontweight="bold", va="center")

            why_sell = str(hb.get("why_sell") or (v.sell_reasons[0] if v.sell_reasons else ""))
            benefit = (hb.get("sell_benefits") or v.sell_benefits or [""])[0]
            bg_ax.text(
                0.61,
                cy + ch * 0.52,
                _wrap_cjk(f"評估：{why_sell}", max_units=19.5, max_lines=3),
                color=TEXT_PRIMARY,
                fontsize=7.2,
                va="top",
                linespacing=1.22,
            )
            if benefit:
                bg_ax.text(
                    0.61,
                    cy + ch * 0.22,
                    _wrap_cjk(f"賣的好處：{benefit}", max_units=19.5, max_lines=2),
                    color="#86EFAC",
                    fontsize=7.0,
                    va="top",
                    linespacing=1.22,
                )
            cursor_in += card_h_in + 0.14

    # --- Section B: Top Buy Candidates Score Breakdown + Mini Charts ---
    cursor_in += 0.12
    bg_ax.text(0.04, y_norm(cursor_in), "2. 精選買進觀察（評分結構＋突破走勢）", color=ACCENT_BLUE, fontsize=10.2, fontweight="bold", va="center")
    cursor_in += 0.22

    if not candidates:
        _draw_box(bg_ax, 0.04, y_norm(cursor_in + 1.2), 0.92, h_norm(1.2), facecolor=BG_CARD)
        bg_ax.text(0.5, y_norm(cursor_in + 0.6), "今日無符合多因子門檻之新買進候選股", color=TEXT_MUTED, ha="center", va="center", fontsize=9.0)
    else:
        # Stacked Horizontal Score Breakdown Chart
        bar_h_in = 1.05
        by = y_norm(cursor_in + bar_h_in)
        bh = h_norm(bar_h_in)
        _draw_box(bg_ax, 0.04, by, 0.92, bh, facecolor=BG_CARD, edgecolor=BORDER_COLOR, lw=0.9, radius=0.014)

        ax_score = fig.add_axes([0.22, by + bh * 0.18, 0.70, bh * 0.66], facecolor=BG_INNER)
        for sp in ax_score.spines.values():
            sp.set_color(BORDER_COLOR)
            sp.set_linewidth(0.8)

        labels = [f"{p.quote.code} {p.quote.name}" for p in candidates][::-1]
        c_list = list(candidates)[::-1]
        d_trend = [float(p.score_breakdown.get("趨勢動能", 0.0)) for p in c_list]
        d_chips = [float(p.score_breakdown.get("法人籌碼", 0.0)) for p in c_list]
        d_fund = [float(p.score_breakdown.get("基本面估值", 0.0)) for p in c_list]
        d_cat = [float(p.score_breakdown.get("催化與風控", 0.0)) for p in c_list]

        ax_score.barh(labels, d_trend, color="#38BDF8", height=0.52, label="趨勢(30)")
        ax_score.barh(labels, d_chips, left=d_trend, color="#F43F5E", height=0.52, label="籌碼(30)")
        left2 = [a + b for a, b in zip(d_trend, d_chips)]
        ax_score.barh(labels, d_fund, left=left2, color="#FBBF24", height=0.52, label="基本面(25)")
        left3 = [a + b for a, b in zip(left2, d_fund)]
        ax_score.barh(labels, d_cat, left=left3, color="#A78BFA", height=0.52, label="催化(15)")

        for idx_s, p in enumerate(c_list):
            tot = p.total_score
            ax_score.text(min(tot + 1.5, 97), idx_s, f"{tot:.1f}分", color=TEXT_PRIMARY, fontsize=7.6, fontweight="bold", va="center")
        ax_score.set_xlim(0, 112)
        ax_score.tick_params(axis="y", labelsize=7.8, colors=TEXT_PRIMARY)
        ax_score.tick_params(axis="x", labelsize=6.8, colors=TEXT_MUTED)
        ax_score.legend(loc="upper center", bbox_to_anchor=(0.5, 1.32), ncol=4, frameon=False, fontsize=6.8, labelcolor=TEXT_PRIMARY)

        cursor_in += bar_h_in + 0.14

        # Candidate mini charts + Why Buy
        for idx_c, pick in enumerate(candidates, start=1):
            c_h_in = 1.38
            cy = y_norm(cursor_in + c_h_in)
            ch = h_norm(c_h_in)
            _draw_box(bg_ax, 0.04, cy, 0.92, ch, facecolor=BG_CARD, edgecolor=BORDER_COLOR, lw=0.9, radius=0.014)

            bb = buy_brief_map.get(pick.quote.code, {})
            zone = str(bb.get("watch_entry_zone") or pick.watch_entry_zone)
            e_lo, e_hi = _parse_first_price(zone)

            ax_p = fig.add_axes([0.075, cy + ch * 0.14, 0.42, ch * 0.70])
            _draw_mini_price_chart(
                ax_p,
                pick.price_history,
                defense_price=pick.invalidation_level,
                entry_zone=(e_lo, e_hi),
                title=f"#{idx_c} {pick.quote.code} {pick.quote.name} ({pick.total_score:.1f}分)",
            )

            why_list = bb.get("why_buy") or pick.why_buy or []
            why_txt = "；".join(why_list[:2])
            risk_txt = (bb.get("risks") or pick.risks or [""])[0]
            stop_txt = str(bb.get("invalidation_level") or fmt_num(pick.invalidation_level, 2))
            zone_short = zone.replace("觀察區間 ", "").split("（")[0].strip()

            bg_ax.text(
                0.575,
                cy + ch * 0.87,
                _wrap_cjk(f"為什麼買：{why_txt}", max_units=19.0, max_lines=3),
                color=TEXT_PRIMARY,
                fontsize=7.2,
                va="top",
                linespacing=1.22,
            )
            bg_ax.text(
                0.575,
                cy + ch * 0.44,
                _wrap_cjk(f"進場：{zone_short}", max_units=19.0, max_lines=2),
                color="#86EFAC",
                fontsize=7.0,
                fontweight="bold",
                va="top",
                linespacing=1.2,
            )
            bg_ax.text(0.575, cy + ch * 0.21, f"失效停損：{stop_txt}", color="#FCA5A5", fontsize=7.0, fontweight="bold", va="center")
            if risk_txt:
                bg_ax.text(
                    0.575,
                    cy + ch * 0.10,
                    _wrap_cjk(f"風險：{risk_txt}", max_units=19.0, max_lines=1),
                    color=TEXT_MUTED,
                    fontsize=6.7,
                    va="center",
                )
            cursor_in += c_h_in + 0.12

    output_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_path, dpi=180, facecolor=BG_CANVAS)
    plt.close(fig)
    return output_path


def render_brief_charts(brief: DailyBrief, output_dir: Path) -> list[Path]:
    """Generate both PNG infographic cards for Telegram and HTML embedding."""
    output_dir.mkdir(parents=True, exist_ok=True)
    p1 = render_overview_card(brief, output_dir / "card_overview.png")
    p2 = render_charts_card(brief, output_dir / "card_charts.png")
    return [p1, p2]
