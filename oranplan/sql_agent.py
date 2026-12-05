"""SQL agent: plan + schema (+ ICL) -> executable SQLite query."""

from __future__ import annotations

import re
from typing import Any, Dict

from .llm import LLMClient

_FENCE_RE = re.compile(r"```(?:sql|sqlite)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)
_LABEL_RE = re.compile(r"^\s*(sql|query|sqlite)\s*:\s*", re.IGNORECASE)


def extract_sql(text: str) -> str:
    text = (text or "").strip()
    match = _FENCE_RE.search(text)
    if match:
        text = match.group(1).strip()
    else:
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    text = _LABEL_RE.sub("", text).strip()
    # Keep only the first statement when the model emits several.
    first = text.find(";")
    if first != -1 and text[first + 1 :].strip():
        text = text[: first + 1]
    return text.strip()


class SQLAgent:
    def __init__(self, cfg: Dict[str, Any], client: LLMClient):
        self.cfg = cfg
        self.client = client

    def generate(self, system: str, question: str, plan: str) -> str:
        if self.cfg.get("sql_include_question", True):
            user = f"Original question:\n{question}\n\nPlan:\n{plan}\n\nWrite the SQLite SQL query now."
        else:
            user = f"Plan:\n{plan}\n\nWrite the SQLite SQL query now."
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ]
        contents = self.client.chat(
            messages,
            temperature=self.cfg["temperature_sql"],
            max_tokens=self.cfg["max_tokens_sql"],
        )
        return extract_sql(contents[0])

    def generate_direct(self, system: str, question: str) -> str:
        """Direct text-to-SQL baseline: no intermediate plan."""
        messages = [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": f"Question:\n{question}\n\nWrite the SQLite SQL query now.",
            },
        ]
        contents = self.client.chat(
            messages,
            temperature=self.cfg["temperature_sql"],
            max_tokens=self.cfg["max_tokens_sql"],
        )
        return extract_sql(contents[0])
