"""OpenAI-compatible LLM client for a local vLLM server."""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import requests


class LLMError(RuntimeError):
    pass


class LLMClient:
    def __init__(self, cfg: Dict[str, Any]):
        self.base_url = cfg["base_url"].rstrip("/")
        self.model = cfg["model"]
        self.api_key = cfg.get("api_key") or ""
        self.enable_thinking = cfg.get("enable_thinking", False)
        self.timeout = cfg.get("request_timeout", 300)
        self.max_retries = cfg.get("max_retries", 4)

    def _headers(self) -> Dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def chat(
        self,
        messages: List[Dict[str, str]],
        temperature: float = 0.0,
        max_tokens: int = 1024,
        top_p: Optional[float] = None,
        n: int = 1,
    ) -> List[str]:
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "n": n,
        }
        if top_p is not None:
            payload["top_p"] = top_p
        if self.enable_thinking is False:
            payload["chat_template_kwargs"] = {"enable_thinking": False}

        url = f"{self.base_url}/chat/completions"
        last_err: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                resp = requests.post(url, json=payload, headers=self._headers(), timeout=self.timeout)
                if resp.status_code >= 400:
                    raise LLMError(f"HTTP {resp.status_code}: {resp.text[:500]}")
                data = resp.json()
                contents = []
                for choice in data.get("choices", []):
                    content = choice.get("message", {}).get("content") or ""
                    contents.append(content)
                if not contents:
                    raise LLMError(f"empty choices: {str(data)[:500]}")
                return contents
            except Exception as exc:  # noqa: BLE001 - retried below
                last_err = exc
                if attempt + 1 < self.max_retries:
                    time.sleep(min(2 ** attempt, 10))
        raise LLMError(f"request failed after {self.max_retries} attempts: {last_err}")
