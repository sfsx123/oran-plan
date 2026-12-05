"""Planner agent: question + schema -> stepwise natural-language plan."""

from __future__ import annotations

import re
from typing import Any, Dict, List

from .llm import LLMClient

_PREFIX_RE = re.compile(r"^\s*(plan|planning|decomposition)\s*:\s*", re.IGNORECASE)


def _clean_plan(text: str) -> str:
    text = (text or "").strip()
    text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    text = _PREFIX_RE.sub("", text)
    return text.strip()


class Planner:
    def __init__(self, cfg: Dict[str, Any], client: LLMClient):
        self.cfg = cfg
        self.client = client

    def generate(self, system: str, question: str, n: int, temperature: float) -> List[str]:
        messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": f"Question:\n{question}\n\nWrite the step-by-step plan now.",
            },
        ]
        plans: List[str] = []
        attempts = 0
        while len(plans) < n and attempts < 3:
            need = n - len(plans)
            contents = self.client.chat(
                messages,
                temperature=temperature,
                max_tokens=self.cfg["max_tokens_plan"],
                top_p=self.cfg.get("top_p"),
                n=need,
            )
            plans.extend(_clean_plan(c) for c in contents)
            attempts += 1
        return plans[:n]
