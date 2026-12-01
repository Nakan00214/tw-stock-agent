"""Dispatcher orchestrating WhatsApp and optional companion channels."""

from __future__ import annotations

import os
from typing import Any

from tw_stock_agent.config import AppConfig
from tw_stock_agent.models import DailyBrief
from tw_stock_agent.notifiers.companions import send_discord, send_email, send_telegram
from tw_stock_agent.notifiers.whatsapp import (
    send_whatsapp_callmebot,
    send_whatsapp_cloud,
    send_whatsapp_twilio,
)
from tw_stock_agent.utils.http import HttpClient


def dispatch_notifications(
    cfg: AppConfig,
    brief: DailyBrief,
    whatsapp_text: str,
    markdown_text: str,
    html_text: str,
    dry_run: bool = False,
    telegram_text: str | None = None,
) -> dict[str, Any]:
    notif_cfg = cfg.settings.get("notifications", {})
    channels = notif_cfg.get("enabled_channels", [])
    tg_max = int(notif_cfg.get("telegram_max_chars", 3900))
    wa_max = int(notif_cfg.get("whatsapp_max_chars_per_message", 1800))
    wa_cloud_max = int(notif_cfg.get("whatsapp_cloud_max_chars", 3600))
    public_url = (os.environ.get("PUBLIC_REPORT_URL") or "").strip()

    if dry_run:
        return {"dry_run": True, "attempted_channels": []}

    http = HttpClient(timeout_sec=20.0)
    results: dict[str, Any] = {}

    for ch in channels:
        try:
            if ch == "telegram":
                res = send_telegram(
                    http,
                    telegram_text if telegram_text is not None else whatsapp_text,
                    parse_mode="HTML" if telegram_text is not None else "",
                    max_chars=tg_max,
                )
                if res:
                    results[ch] = f"sent ({len(res)} msg)"
            elif ch == "whatsapp_cloud":
                res = send_whatsapp_cloud(http, whatsapp_text, brief, max_chars=wa_cloud_max, public_url=public_url)
                if res:
                    results[ch] = f"sent ({len(res)} msg)"
            elif ch == "whatsapp_callmebot":
                res = send_whatsapp_callmebot(http, whatsapp_text, max_chars=wa_max)
                if res:
                    results[ch] = f"sent ({len(res)} msg)"
            elif ch == "whatsapp_twilio":
                res = send_whatsapp_twilio(whatsapp_text, max_chars=min(wa_max, 1500))
                if res:
                    results[ch] = f"sent ({len(res)} msg)"
            elif ch == "discord":
                res = send_discord(http, whatsapp_text)
                if res:
                    results[ch] = f"sent ({len(res)} msg)"
            elif ch == "email":
                sent = send_email(
                    subject=f"[台股 AI 簡報] {brief.market_date} — {brief.market_headline[:40]}",
                    text_body=markdown_text,
                    html_body=html_text,
                )
                if sent:
                    results[ch] = "sent"
        except Exception as exc:
            results[ch] = f"error: {type(exc).__name__}: {exc}"

    return results
