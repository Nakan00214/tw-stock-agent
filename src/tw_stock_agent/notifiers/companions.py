"""Companion notification channels: Telegram, Discord, and Email (SMTP)."""

from __future__ import annotations

import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any

from tw_stock_agent.notifiers.whatsapp import split_message
from tw_stock_agent.utils.http import HttpClient


def send_telegram(http: HttpClient, text: str, parse_mode: str = "HTML", max_chars: int = 3900) -> list[dict[str, Any]]:
    token = (os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip()
    chat_id = (os.environ.get("TELEGRAM_CHAT_ID") or "").strip()
    if not (token and chat_id):
        return []

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    results = []
    for chunk in split_message(text, max_chars=max_chars):
        payload: dict[str, Any] = {
            "chat_id": chat_id,
            "text": chunk,
            "disable_web_page_preview": True,
        }
        if parse_mode:
            payload["parse_mode"] = parse_mode
        try:
            res = http.post_json(url, payload=payload, timeout=15.0)
        except Exception:
            if parse_mode:
                # Fallback to plain text if Telegram rejects HTML tags
                payload.pop("parse_mode", None)
                res = http.post_json(url, payload=payload, timeout=15.0)
            else:
                raise
        results.append(res)
    return results


def send_discord(http: HttpClient, text: str) -> list[int]:
    webhook = (os.environ.get("DISCORD_WEBHOOK_URL") or "").strip()
    if not webhook:
        return []
    statuses = []
    for chunk in split_message(text, max_chars=1900):
        resp = http.session.post(webhook, json={"content": chunk}, timeout=15.0)
        resp.raise_for_status()
        statuses.append(resp.status_code)
    return statuses


def send_email(subject: str, text_body: str, html_body: str) -> bool:
    host = (os.environ.get("SMTP_HOST") or "").strip()
    port = int(os.environ.get("SMTP_PORT") or "587")
    user = (os.environ.get("SMTP_USER") or "").strip()
    password = (os.environ.get("SMTP_PASSWORD") or "").strip()
    to_addr = (os.environ.get("EMAIL_TO") or "").strip()
    if not (host and user and password and to_addr):
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = user
    msg["To"] = to_addr
    msg.attach(MIMEText(text_body, "plain", "utf-8"))
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    with smtplib.SMTP(host, port, timeout=20.0) as server:
        server.starttls()
        server.login(user, password)
        server.sendmail(user, [x.strip() for x in to_addr.split(",") if x.strip()], msg.as_string())
    return True
