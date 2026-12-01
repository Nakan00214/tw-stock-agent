"""Tests for Multi-LLM config resolution, fallback behavior, and report formatters."""

from tw_stock_agent.analysis.pipeline import build_demo_bundle
from tw_stock_agent.llm.client import LlmConfig, MultiLlmClient, _extract_json_object, resolve_llm_config
from tw_stock_agent.llm.synthesizer import synthesize_brief
from tw_stock_agent.reporting.formatter import (
    format_html_dashboard,
    format_markdown_report,
    format_telegram_digest,
    format_whatsapp_digest,
)
from tw_stock_agent.utils.http import HttpClient


def test_resolve_llm_config_priority(monkeypatch) -> None:
    for key in ("LLM_PROVIDER", "GEMINI_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OLLAMA_MODEL"):
        monkeypatch.delenv(key, raising=False)
    assert resolve_llm_config().provider == "rule_based"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    assert resolve_llm_config().provider == "anthropic"

    monkeypatch.setenv("GEMINI_API_KEY", "AIza-test")
    assert resolve_llm_config().provider == "gemini"

    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-openai-test")
    assert resolve_llm_config().provider == "openai"


def test_extract_json_object_from_fences() -> None:
    raw = 'Here is the brief:\n```json\n{"market_headline": "測試盤勢", "buy_picks": []}\n```'
    parsed = _extract_json_object(raw)
    assert parsed["market_headline"] == "測試盤勢"


def test_synthesize_brief_falls_back_on_llm_error() -> None:
    class FailingClient(MultiLlmClient):
        def generate_structured_json(self, system_prompt: str, user_prompt: str) -> dict:
            raise RuntimeError("Simulated API outage")

    bundle = build_demo_bundle()
    failing = FailingClient(HttpClient(), LlmConfig(provider="gemini", api_key="bad", model="gemini-2.5-flash"))
    brief = synthesize_brief(bundle, allow_fallback=True, llm_client=failing)
    assert "rule_based" in brief.llm_provider_used
    assert len(brief.holdings_briefs) == 2
    assert len(brief.buy_picks) == 2


def test_formatters_output_clean_structured_sections() -> None:
    bundle = build_demo_bundle()
    brief = synthesize_brief(bundle, llm_client=MultiLlmClient(HttpClient(), LlmConfig(provider="rule_based")))

    wa = format_whatsapp_digest(brief, public_report_url="https://example.github.io/tw-stock-agent/")
    assert "台股 AI 每日投資簡報" in wa
    assert "持股診斷：要不要賣？" in wa
    assert "賣的好處" in wa
    assert "可以買什麼？" in wa
    assert "為什麼買" in wa
    assert "https://example.github.io/tw-stock-agent/" in wa

    tg = format_telegram_digest(brief, public_report_url="https://example.github.io/tw-stock-agent/")
    assert "<b>台股 AI 盤後完整總結</b>" in tg
    assert "<b>【持股診斷：要不要賣？】</b>" in tg
    assert "<b>賣的好處</b>" in tg
    assert "<b>【精選觀察：可以買什麼？】</b>" in tg

    md = format_markdown_report(brief)
    assert "## 2. 持股診斷" in md
    assert "## 3. 精選買進觀察" in md

    html_doc = format_html_dashboard(brief)
    assert "<!DOCTYPE html>" in html_doc
    assert "台積電" in html_doc
    assert "聯發科" in html_doc
