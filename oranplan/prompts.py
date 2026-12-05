"""Prompt composition for the planner and SQL agents."""

from __future__ import annotations

from typing import Any, Dict, Sequence

from .config import read_prompt


def format_icl(examples: Sequence[Dict[str, Any]]) -> str:
    blocks = []
    for i, ex in enumerate(examples, start=1):
        blocks.append(
            f"Example {i} (db: {ex.get('db_id', '?')})\n"
            f"Question: {ex.get('question', '').strip()}\n"
            f"SQL: {ex.get('query', '').strip()}"
        )
    return "\n\n".join(blocks)


def compose_planner_system(cfg: Dict[str, Any], schema_text: str, guidelines: str, entity_linking: str) -> str:
    sections = [read_prompt(cfg, "planner_system")]
    sections.append("=== Retrieved database schema ===\n" + schema_text)
    if guidelines:
        sections.append(
            "=== Planner guidelines (feedback-guided meta-prompting) ===\n" + guidelines
        )
    if entity_linking:
        sections.append("=== Entity linking guidelines ===\n" + entity_linking)
    return "\n\n".join(s for s in sections if s)


def compose_sql_system(cfg: Dict[str, Any], schema_text: str, icl_text: str) -> str:
    sections = [read_prompt(cfg, "sql_agent_system")]
    sections.append("=== Retrieved database schema ===\n" + schema_text)
    if icl_text:
        sections.append("=== In-context examples (question -> gold SQL) ===\n" + icl_text)
    return "\n\n".join(s for s in sections if s)


def compose_sql_direct_system(cfg: Dict[str, Any], schema_text: str, icl_text: str) -> str:
    sections = [read_prompt(cfg, "sql_direct_system")]
    sections.append("=== Retrieved database schema ===\n" + schema_text)
    if icl_text:
        sections.append("=== In-context examples (question -> gold SQL) ===\n" + icl_text)
    return "\n\n".join(s for s in sections if s)
