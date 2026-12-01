"""Tests for WhatsApp message splitting, Cloud API 24h template fallback, and CallMeBot."""

from unittest.mock import MagicMock

from tw_stock_agent.analysis.pipeline import build_demo_bundle
from tw_stock_agent.llm.client import LlmConfig, MultiLlmClient
from tw_stock_agent.llm.synthesizer import synthesize_brief
from tw_stock_agent.notifiers.whatsapp import (
    send_whatsapp_callmebot,
    send_whatsapp_cloud,
    split_message,
)
from tw_stock_agent.utils.http import HttpClient


def test_split_message_preserves_all_content() -> None:
    text = "\n\n".join([f"區塊 {i} " + ("內容" * 50) for i in range(6)])
    chunks = split_message(text, max_chars=250)
    assert len(chunks) > 1
    assert all(len(c) <= 250 for c in chunks)
    assert "區塊 0" in chunks[0]
    assert "區塊 5" in chunks[-1]


def test_whatsapp_cloud_template_fallback_on_131047(monkeypatch) -> None:
    monkeypatch.setenv("WHATSAPP_CLOUD_TOKEN", "tok")
    monkeypatch.setenv("WHATSAPP_CLOUD_PHONE_NUMBER_ID", "12345")
    monkeypatch.setenv("WHATSAPP_CLOUD_TO", "886912345678")
    monkeypatch.setenv("WHATSAPP_CLOUD_TEMPLATE_NAME", "daily_tw_stock_brief")

    http = HttpClient()
    mock_resp = MagicMock()
    mock_resp.status_code = 400
    mock_resp.json.return_value = {"error": {"code": 131047, "message": "Re-engagement message"}}
    http.session.post = MagicMock(return_value=mock_resp)
    http.post_json = MagicMock(return_value={"messages": [{"id": "wamid.tpl"}]})

    brief = synthesize_brief(build_demo_bundle(), llm_client=MultiLlmClient(http, LlmConfig(provider="rule_based")))
    res = send_whatsapp_cloud(http, "長訊息內容", brief, public_url="https://example.com")
    assert len(res) == 1
    assert res[0]["template_fallback"] is True
    assert http.post_json.called


def test_whatsapp_callmebot_chunks(monkeypatch) -> None:
    monkeypatch.setenv("WHATSAPP_CALLMEBOT_PHONE", "+886912345678")
    monkeypatch.setenv("WHATSAPP_CALLMEBOT_APIKEY", "999999")
    http = HttpClient()
    http.get_text = MagicMock(return_value="Message queued")
    res = send_whatsapp_callmebot(http, "A\n\nB", max_chars=100)
    assert res == ["Message queued"]
    assert http.get_text.called


def test_send_telegram_html_and_fallback(monkeypatch) -> None:
    from tw_stock_agent.notifiers.companions import send_telegram

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "999888")

    http = HttpClient()
    http.post_json = MagicMock(side_effect=[RuntimeError("HTML parse failed"), {"ok": True}])
    res = send_telegram(http, "<b>Test</b>", parse_mode="HTML")
    assert len(res) == 1
    assert res[0]["ok"] is True
    assert http.post_json.call_count == 2


def test_send_telegram_with_photos(tmp_path, monkeypatch) -> None:
    from tw_stock_agent.notifiers.companions import send_telegram

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:abc")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "999888")

    img1 = tmp_path / "card_overview.png"
    img2 = tmp_path / "card_charts.png"
    img1.write_bytes(b"\x89PNG\r\n\x1a\nfake1")
    img2.write_bytes(b"\x89PNG\r\n\x1a\nfake2")

    http = HttpClient()
    mock_photo_resp = MagicMock()
    mock_photo_resp.raise_for_status = MagicMock()
    mock_photo_resp.json.return_value = {"ok": True, "result": {"photo": []}}
    http.session.post = MagicMock(return_value=mock_photo_resp)
    http.post_json = MagicMock(return_value={"ok": True})

    res = send_telegram(
        http,
        "<b>Summary</b>",
        parse_mode="HTML",
        photo_paths=[img1, img2],
        photo_captions=["Cap 1", "Cap 2"],
    )
    assert len(res) == 3
    assert http.session.post.call_count == 2
    assert http.post_json.call_count == 1
