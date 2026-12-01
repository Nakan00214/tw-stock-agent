"""WhatsApp notifiers: Meta WhatsApp Cloud API, CallMeBot personal API, and Twilio WhatsApp."""

from __future__ import annotations

import os
import time
import urllib.parse
from typing import Any

import requests

from tw_stock_agent.models import DailyBrief
from tw_stock_agent.utils.http import HttpClient


def split_message(text: str, max_chars: int = 1800) -> list[str]:
    """Split long report cleanly along double-newline or single-newline boundaries."""
    if len(text) <= max_chars:
        return [text]
    chunks: list[str] = []
    current = ""
    for block in text.split("\n\n"):
        candidate = f"{current}\n\n{block}".strip() if current else block
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
            current = ""
        if len(block) <= max_chars:
            current = block
        else:
            # Split long single block line by line
            line_buf = ""
            for line in block.splitlines():
                next_buf = f"{line_buf}\n{line}".strip() if line_buf else line
                if len(next_buf) <= max_chars:
                    line_buf = next_buf
                else:
                    if line_buf:
                        chunks.append(line_buf)
                    line_buf = line[:max_chars]
            current = line_buf
    if current:
        chunks.append(current)
    return chunks


def send_whatsapp_cloud(
    http: HttpClient,
    text: str,
    brief: DailyBrief,
    max_chars: int = 3600,
    public_url: str = "",
) -> list[dict[str, Any]]:
    """Send via Meta WhatsApp Cloud API; falls back to template if 24h session window expired (131047)."""
    token = (os.environ.get("WHATSAPP_CLOUD_TOKEN") or "").strip()
    phone_id = (os.environ.get("WHATSAPP_CLOUD_PHONE_NUMBER_ID") or "").strip()
    to_number = (os.environ.get("WHATSAPP_CLOUD_TO") or "").strip()
    template_name = (os.environ.get("WHATSAPP_CLOUD_TEMPLATE_NAME") or "").strip()
    template_lang = (os.environ.get("WHATSAPP_CLOUD_TEMPLATE_LANG") or "zh_TW").strip()

    if not (token and phone_id and to_number):
        return []

    url = f"https://graph.facebook.com/v21.0/{phone_id}/messages"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }

    results: list[dict[str, Any]] = []
    chunks = split_message(text, max_chars=max_chars)
    for idx, chunk in enumerate(chunks, start=1):
        prefix = f"({idx}/{len(chunks)})\n" if len(chunks) > 1 else ""
        payload = {
            "messaging_product": "whatsapp",
            "to": to_number,
            "type": "text",
            "text": {"preview_url": bool(public_url), "body": f"{prefix}{chunk}"},
        }
        resp = http.session.post(url, json=payload, headers=headers, timeout=20.0)
        if resp.status_code < 300:
            results.append(resp.json())
            continue

        # Check Meta error code 131047 (outside 24h customer service window)
        err_body = {}
        try:
            err_body = resp.json()
        except Exception:
            pass
        err_code = ((err_body.get("error") or {}).get("code"))
        if err_code == 131047 and template_name:
            tpl_payload = {
                "messaging_product": "whatsapp",
                "to": to_number,
                "type": "template",
                "template": {
                    "name": template_name,
                    "language": {"code": template_lang},
                    "components": [
                        {
                            "type": "body",
                            "parameters": [
                                {"type": "text", "text": brief.market_date},
                                {"type": "text", "text": brief.market_headline[:200]},
                                {
                                    "type": "text",
                                    "text": (public_url or brief.action_plan_today)[:200],
                                },
                            ],
                        }
                    ],
                },
            }
            tpl_resp = http.post_json(url, payload=tpl_payload, headers=headers, timeout=20.0)
            results.append({"template_fallback": True, "response": tpl_resp})
            break
        resp.raise_for_status()
    return results


def send_whatsapp_callmebot(
    http: HttpClient,
    text: str,
    max_chars: int = 1800,
) -> list[str]:
    """Send personal WhatsApp message via CallMeBot free API."""
    phone = (os.environ.get("WHATSAPP_CALLMEBOT_PHONE") or "").strip()
    apikey = (os.environ.get("WHATSAPP_CALLMEBOT_APIKEY") or "").strip()
    if not (phone and apikey):
        return []

    outputs: list[str] = []
    chunks = split_message(text, max_chars=max_chars)
    for idx, chunk in enumerate(chunks, start=1):
        prefix = f"[{idx}/{len(chunks)}]\n" if len(chunks) > 1 else ""
        encoded_msg = urllib.parse.quote(f"{prefix}{chunk}")
        encoded_phone = urllib.parse.quote(phone)
        encoded_key = urllib.parse.quote(apikey)
        url = (
            f"https://api.callmebot.com/whatsapp.php?"
            f"phone={encoded_phone}&text={encoded_msg}&apikey={encoded_key}"
        )
        res_text = http.get_text(url, timeout=20.0)
        outputs.append(res_text[:200])
        if idx < len(chunks):
            time.sleep(1.5)
    return outputs


def send_whatsapp_twilio(text: str, max_chars: int = 1500) -> list[dict[str, Any]]:
    """Send WhatsApp message via Twilio REST API."""
    sid = (os.environ.get("TWILIO_ACCOUNT_SID") or "").strip()
    auth = (os.environ.get("TWILIO_AUTH_TOKEN") or "").strip()
    from_num = (os.environ.get("TWILIO_WHATSAPP_FROM") or "").strip()
    to_num = (os.environ.get("TWILIO_WHATSAPP_TO") or "").strip()
    if not (sid and auth and from_num and to_num):
        return []

    url = f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json"
    results: list[dict[str, Any]] = []
    chunks = split_message(text, max_chars=max_chars)
    for idx, chunk in enumerate(chunks, start=1):
        prefix = f"({idx}/{len(chunks)})\n" if len(chunks) > 1 else ""
        resp = requests.post(
            url,
            data={"From": from_num, "To": to_num, "Body": f"{prefix}{chunk}"},
            auth=(sid, auth),
            timeout=20.0,
        )
        resp.raise_for_status()
        results.append(resp.json())
    return results
