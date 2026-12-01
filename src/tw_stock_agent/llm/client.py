"""Multi-LLM client supporting Gemini, OpenAI (+ compatible endpoints), Anthropic Claude, and Ollama."""

from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import dataclass
from typing import Any

from tw_stock_agent.utils.http import HttpClient


@dataclass
class LlmConfig:
    provider: str
    api_key: str = ""
    model: str = ""
    base_url: str = ""


def resolve_llm_config() -> LlmConfig:
    requested = (os.environ.get("LLM_PROVIDER") or "auto").strip().lower()

    if requested in ("rule_based", "none", "offline"):
        return LlmConfig(provider="rule_based")

    def gemini_cfg() -> LlmConfig:
        return LlmConfig(
            provider="gemini",
            api_key=(os.environ.get("GEMINI_API_KEY") or "").strip(),
            model=(os.environ.get("GEMINI_MODEL") or "gemini-3.5-flash-lite").strip(),
        )

    def openai_cfg() -> LlmConfig:
        return LlmConfig(
            provider="openai",
            api_key=(os.environ.get("OPENAI_API_KEY") or "").strip(),
            model=(os.environ.get("OPENAI_MODEL") or "gpt-4o-mini").strip(),
            base_url=(os.environ.get("OPENAI_BASE_URL") or "https://api.openai.com/v1").strip().rstrip("/"),
        )

    def anthropic_cfg() -> LlmConfig:
        return LlmConfig(
            provider="anthropic",
            api_key=(os.environ.get("ANTHROPIC_API_KEY") or "").strip(),
            model=(os.environ.get("ANTHROPIC_MODEL") or "claude-sonnet-4-20250514").strip(),
        )

    def ollama_cfg() -> LlmConfig:
        return LlmConfig(
            provider="ollama",
            model=(os.environ.get("OLLAMA_MODEL") or "").strip(),
            base_url=(os.environ.get("OLLAMA_BASE_URL") or "http://localhost:11434").strip().rstrip("/"),
        )

    if requested == "gemini":
        return gemini_cfg()
    if requested == "openai":
        return openai_cfg()
    if requested == "anthropic":
        return anthropic_cfg()
    if requested == "ollama":
        cfg = ollama_cfg()
        if not cfg.model:
            cfg.model = "qwen2.5:14b"
        return cfg

    # auto detection
    if os.environ.get("GEMINI_API_KEY", "").strip():
        return gemini_cfg()
    if os.environ.get("OPENAI_API_KEY", "").strip():
        return openai_cfg()
    if os.environ.get("ANTHROPIC_API_KEY", "").strip():
        return anthropic_cfg()
    if os.environ.get("OLLAMA_MODEL", "").strip():
        return ollama_cfg()
    return LlmConfig(provider="rule_based")


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("LLM response JSON is not an object")
    return data


class MultiLlmClient:
    def __init__(self, http: HttpClient, cfg: LlmConfig | None = None) -> None:
        self.http = http
        self.cfg = cfg or resolve_llm_config()

    def generate_structured_json(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        p = self.cfg.provider
        if p == "gemini":
            return self._call_gemini(system_prompt, user_prompt)
        if p == "openai":
            return self._call_openai(system_prompt, user_prompt)
        if p == "anthropic":
            return self._call_anthropic(system_prompt, user_prompt)
        if p == "ollama":
            return self._call_ollama(system_prompt, user_prompt)
        raise RuntimeError(f"Provider {p} does not use remote LLM calls")

    def _call_gemini(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        if not self.cfg.api_key:
            raise ValueError("Missing GEMINI_API_KEY")

        fallback_models = [
            "gemini-3.5-flash-lite",
            "gemini-4-hydrogen",
            "gemini-3.8-flash",
            "gemini-3.6-flash",
            "gemini-2.5-flash-lite",
        ]
        candidates: list[str] = []
        for name in [self.cfg.model, *fallback_models]:
            if name and name not in candidates:
                candidates.append(name)

        last_exc: Exception | None = None
        for idx, model_name in enumerate(candidates):
            url = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model_name}:generateContent"
            )
            gen_cfg: dict[str, Any] = {"responseMimeType": "application/json"}
            if not model_name.startswith(("gemini-3", "gemini-4")):
                gen_cfg["temperature"] = 0.2
            payload = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                "generationConfig": gen_cfg,
            }
            try:
                res = self.http.post_json(
                    url,
                    payload=payload,
                    headers={"x-goog-api-key": self.cfg.api_key, "Content-Type": "application/json"},
                    timeout=60.0,
                )
                parts = res["candidates"][0]["content"]["parts"]
                non_thought = [p["text"] for p in parts if not p.get("thought") and "text" in p]
                text = "\n".join(non_thought) if non_thought else parts[0]["text"]
                parsed = _extract_json_object(text)
                self.cfg.model = model_name
                return parsed
            except Exception as exc:
                last_exc = exc
                resp = getattr(exc, "response", None)
                status = getattr(resp, "status_code", None)
                detail = str(exc)
                if resp is not None:
                    try:
                        detail = f"HTTP {status}: {(resp.text or '').strip()[:240]}"
                    except Exception:
                        detail = f"HTTP {status}: {exc}"
                safe_detail = detail.replace(self.cfg.api_key, "***")
                print(
                    f"[tw-stock-agent] Gemini model '{model_name}' failed ({type(exc).__name__}): {safe_detail}",
                    file=sys.stderr,
                )
                if status in (400, 401) and ("API_KEY" in safe_detail or "API key" in safe_detail):
                    raise RuntimeError(f"Gemini auth error ({status}): {safe_detail[:120]}") from exc
                if idx + 1 < len(candidates):
                    continue
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("No Gemini model candidates available")

    def _call_openai(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        if not self.cfg.api_key:
            raise ValueError("Missing OPENAI_API_KEY")
        url = f"{self.cfg.base_url}/chat/completions"
        payload = {
            "model": self.cfg.model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        res = self.http.post_json(
            url,
            payload=payload,
            headers={
                "Authorization": f"Bearer {self.cfg.api_key}",
                "Content-Type": "application/json",
            },
            timeout=45.0,
        )
        text = res["choices"][0]["message"]["content"]
        return _extract_json_object(text)

    def _call_anthropic(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        if not self.cfg.api_key:
            raise ValueError("Missing ANTHROPIC_API_KEY")
        url = "https://api.anthropic.com/v1/messages"
        payload = {
            "model": self.cfg.model,
            "max_tokens": 2800,
            "temperature": 0.2,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        res = self.http.post_json(
            url,
            payload=payload,
            headers={
                "x-api-key": self.cfg.api_key,
                "anthropic-version": "2023-06-01",
                "Content-Type": "application/json",
            },
            timeout=45.0,
        )
        text = res["content"][0]["text"]
        return _extract_json_object(text)

    def _call_ollama(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        url = f"{self.cfg.base_url}/api/chat"
        payload = {
            "model": self.cfg.model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0.2},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        res = self.http.post_json(
            url,
            payload=payload,
            headers={"Content-Type": "application/json"},
            timeout=90.0,
        )
        text = res["message"]["content"]
        return _extract_json_object(text)
