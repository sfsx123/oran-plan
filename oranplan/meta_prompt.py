"""Feedback-guided meta-prompting: distill clustered planner failures into
generalizable planner guidelines.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List

from .config import read_prompt
from .evaluate import load_jsonl, write_json
from .llm import LLMClient

CATEGORY_PATTERNS = [
    ("arithmetic", r"arithmetic|percentage|percent|ratio|sum|average|division|aggregat|计算|百分比|比例|平均|求和"),
    ("hypothetical", r"hypothetical|counterfactual|assume|suppose|\bif\b|假设|如果|假如"),
    ("entity_linking", r"entity|transliter|surface form|mismatch|name match|实体|音译|名称|拼写"),
    ("temporal", r"date|time|year|month|day|age|temporal|时间|日期|年龄"),
    ("join", r"join|foreign key|relationship|连接|关联"),
    ("ranking", r"rank|top|order|limit|highest|lowest|排序|最多|最少|最高|最低"),
    ("scope", r"scope|group|distinct|projection|column|分组|去重|列"),
]


def classify(record: Dict[str, Any]) -> str:
    explicit = str(record.get("error_type") or "").strip().lower()
    if explicit:
        return explicit
    blob = " ".join(
        str(record.get(k) or "")
        for k in ("feedback", "pred_error", "question", "plan", "sql")
    ).lower()
    for name, pattern in CATEGORY_PATTERNS:
        if re.search(pattern, blob):
            return name
    return "other"


def cluster(records: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
    clusters: Dict[str, List[Dict[str, Any]]] = {}
    for record in records:
        clusters.setdefault(classify(record), []).append(record)
    return clusters


def _format_cluster(name: str, items: List[Dict[str, Any]], max_items: int = 6) -> str:
    lines = [f"### Cluster: {name} ({len(items)} cases)"]
    for i, item in enumerate(items[:max_items], start=1):
        lines.append(f"[{i}] db={item.get('db_id', '?')}")
        lines.append(f"Question: {item.get('question', '')}")
        if item.get("plan"):
            lines.append(f"Planner output: {item['plan']}")
        if item.get("selected_sql") or item.get("sql"):
            lines.append(f"SQL: {item.get('selected_sql') or item.get('sql')}")
        if item.get("gold_sql"):
            lines.append(f"Gold SQL: {item['gold_sql']}")
        if item.get("feedback"):
            lines.append(f"Human feedback: {item['feedback']}")
        if item.get("exec"):
            lines.append(f"Execution: {json.dumps(item['exec'], ensure_ascii=False)}")
    if len(items) > max_items:
        lines.append(f"... ({len(items) - max_items} more cases omitted)")
    return "\n".join(lines)


def build_messages(existing: str, clusters: Dict[str, List[Dict[str, Any]]]) -> List[Dict[str, str]]:
    system = (
        "You are improving the system prompt of a planning agent for a text-to-SQL system. "
        "You will receive clustered planner failure cases from a held-out set, each with an "
        "optional human feedback note, plus the current planner guidelines. "
        "Write concise, generalizable guidelines that would prevent these classes of errors "
        "on unseen questions and databases. "
        "Critical requirements: (1) rules must be domain- and database-agnostic; never encode "
        "specific table names, column names, entity values, years, or SQL templates; "
        "(2) only add a rule when the failure pattern is supported by at least two cases or by "
        "the existing guidelines; (3) prefer a short, high-signal checklist over a long list; "
        "merge and deduplicate; (4) keep existing rules that remain broadly useful and remove "
        "over-specific ones. Output ONLY the full updated Markdown guidelines, with category "
        "headings and bullet points."
    )
    body = ["## Current planner guidelines", existing or "(none)", "", "## Clustered failure cases", ""]
    for name in sorted(clusters):
        body.append(_format_cluster(name, clusters[name]))
        body.append("")
    body.append(
        "Rewrite the full planner guidelines now. Preserve broadly useful existing rules and "
        "add only concise, cross-database rules that address the failure clusters. Keep it "
        "under 700 words and avoid database-specific details."
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n".join(body)},
    ]


def export_failures(
    predictions_path: str, output_path: str, mode: str = "ex", db: str = None
) -> int:
    """Convert a predictions.jsonl into a failures.jsonl for meta-prompting."""
    records = load_jsonl(predictions_path)
    if db:
        records = [r for r in records if r.get("db_id") == db]
    out: List[Dict[str, Any]] = []
    for record in records:
        ex = record.get("exec", {})
        failed = False
        if mode in ("ex", "all") and not ex.get("ex"):
            failed = True
        if mode in ("va", "all") and not ex.get("va"):
            failed = True
        if not failed:
            continue
        plans = record.get("plans") or []
        out.append(
            {
                "id": record.get("id"),
                "db_id": record.get("db_id"),
                "question": record.get("question"),
                "reasoning_type": record.get("reasoning_type"),
                "plan": plans[0] if plans else "",
                "selected_sql": record.get("selected_sql"),
                "gold_sql": record.get("gold_sql"),
                "exec": ex,
                "pred_error": ex.get("pred_error"),
                "feedback": "",
            }
        )
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        for row in out:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(out)


def refine(
    cfg: Dict[str, Any],
    failures_path: str,
    output_path: str,
    existing_path: str = None,
) -> Dict[str, Any]:
    records = load_jsonl(failures_path)
    clusters = cluster(records)
    existing = ""
    if existing_path and os.path.exists(existing_path):
        existing = open(existing_path, encoding="utf-8").read().strip()
    else:
        existing = read_prompt(cfg, "planner_guidelines")
    client = LLMClient(cfg)
    contents = client.chat(
        build_messages(existing, clusters),
        temperature=0.3,
        max_tokens=cfg.get("max_tokens_plan", 1024),
    )
    guidelines = contents[0].strip()
    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    with open(output_path, "w", encoding="utf-8") as fh:
        fh.write(guidelines + "\n")
    summary = {
        "n_failures": len(records),
        "clusters": {name: len(items) for name, items in sorted(clusters.items())},
        "output": os.path.abspath(output_path),
    }
    write_json(os.path.splitext(output_path)[0] + ".clusters.json", summary)
    return summary
