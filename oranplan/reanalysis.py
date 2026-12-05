"""Offline re-scoring of saved predictions with the Archer Algorithm 1 metric.

No model calls: this only re-executes the saved SQL against the databases.
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional

from .data import db_path
from .evaluate import dedupe_records, load_jsonl, summarize, write_json
from .execution import (
    archer_results_match,
    execute,
    has_outer_order_by,
    results_match,
)


def _candidate_correct(db_file: str, gold, sql: str, gold_sql: str, timeout: float) -> bool:
    result = execute(db_file, sql or "", timeout=timeout)
    return bool(result.ok and archer_results_match(gold, result, gold_sql))


def analyze_record(
    record: Dict[str, Any],
    data_dir: str,
    database_subdir: str = "database",
    timeout: float = 30.0,
) -> Dict[str, Any]:
    db_file = db_path(data_dir, record["db_id"], database_subdir)
    gold_sql = record.get("gold_sql", "")
    gold = execute(db_file, gold_sql, timeout=timeout)
    pred = execute(db_file, record.get("selected_sql", ""), timeout=timeout)

    legacy_ex = results_match(gold, pred, ordered=False)
    ordered_ex = results_match(gold, pred, ordered=True)
    archer_ex = archer_results_match(gold, pred, gold_sql)

    candidates = record.get("candidates") or []
    candidate_correct: List[bool] = []
    first_valid_index: Optional[int] = None
    for i, cand in enumerate(candidates):
        if cand.get("valid") and first_valid_index is None:
            first_valid_index = i
        candidate_correct.append(
            _candidate_correct(
                db_file, gold, cand.get("sql", ""), gold_sql, timeout
            )
        )

    first_any = candidate_correct[0] if candidate_correct else False
    first_valid = (
        candidate_correct[first_valid_index]
        if first_valid_index is not None
        else False
    )

    out = dict(record)
    out["gold_has_order_by"] = has_outer_order_by(gold_sql)
    out["exec"] = {
        "va": bool(pred.ok),
        "ex": bool(legacy_ex),
        "ex_ordered": bool(ordered_ex),
        "ex_archer": bool(archer_ex),
        "gold_ok": bool(gold.ok),
        "pred_error": pred.error,
        "gold_error": gold.error,
    }
    out["candidate_archer_correct"] = candidate_correct
    out["selection_policies"] = {
        "vote": bool(archer_ex),
        "first_any": bool(first_any),
        "first_valid": bool(first_valid),
        "n_candidates": len(candidates),
        "selected_index": record.get("selected_index"),
    }
    if legacy_ex != archer_ex:
        out["flip"] = {
            "direction": "archer_accepts" if archer_ex else "archer_rejects",
            "legacy_ex": bool(legacy_ex),
            "archer_ex": bool(archer_ex),
            "gold_has_order_by": out["gold_has_order_by"],
        }
    return out


def reanalyze_file(
    predictions: str,
    data_dir: str,
    output_dir: str,
    database_subdir: str = "database",
    timeout: float = 30.0,
) -> Dict[str, Any]:
    raw = load_jsonl(predictions)
    records = dedupe_records(raw)
    analyzed = [
        analyze_record(r, data_dir, database_subdir, timeout) for r in records
    ]
    metrics = summarize(analyzed)

    flips = [r for r in analyzed if r.get("flip")]
    selection = [
        r for r in analyzed if r.get("selection_policies", {}).get("n_candidates", 0) > 1
    ]
    selection_counts = {"n": len(selection), "vote": 0, "first_any": 0, "first_valid": 0}
    for r in selection:
        pol = r["selection_policies"]
        for key in ("vote", "first_any", "first_valid"):
            selection_counts[key] += int(bool(pol.get(key)))

    summary = {
        "predictions": os.path.abspath(predictions),
        "raw_records": len(raw),
        "deduped_records": len(records),
        "duplicates_removed": len(raw) - len(records),
        "metrics": metrics,
        "flips": {
            "n": len(flips),
            "archer_accepts": sum(1 for r in flips if r["flip"]["direction"] == "archer_accepts"),
            "archer_rejects": sum(1 for r in flips if r["flip"]["direction"] == "archer_rejects"),
        },
        "selection_policies": {
            "n_multi_candidate": selection_counts["n"],
            "vote_correct": selection_counts["vote"],
            "first_any_correct": selection_counts["first_any"],
            "first_valid_correct": selection_counts["first_valid"],
        },
    }

    os.makedirs(output_dir, exist_ok=True)
    with open(os.path.join(output_dir, "reanalysis.jsonl"), "w", encoding="utf-8") as fh:
        for record in analyzed:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    write_json(os.path.join(output_dir, "reanalysis.json"), summary)
    # Also emit metrics.json so scripts/summarize_runs.py can pick it up.
    write_json(os.path.join(output_dir, "metrics.json"), metrics)
    _write_markdown(os.path.join(output_dir, "reanalysis.md"), summary, flips)
    return summary


def _write_markdown(path: str, summary: Dict[str, Any], flips: List[Dict[str, Any]]) -> None:
    o = summary["metrics"]["overall"]
    pol = summary["selection_policies"]
    lines = [
        "# Archer re-scoring",
        "",
        f"- Predictions: `{summary['predictions']}`",
        f"- Records: {summary['deduped_records']} "
        f"(duplicates removed: {summary['duplicates_removed']})",
        "",
        "| metric | value |",
        "| --- | --- |",
        f"| Archer EX | **{o.get('ex_archer', o['ex'])}%** "
        f"({o.get('ex_archer_count', o['ex_count'])}/{o['n']}) |",
        f"| Legacy positional EX | {o['ex']}% ({o['ex_count']}/{o['n']}) |",
        f"| Ordered positional EX | {o['ex_ordered']}% |",
        f"| SQL validity | {o['va']}% ({o['va_count']}/{o['n']}) |",
        "",
        "## Flips between legacy and Archer EX",
        "",
        f"- Total flips: {summary['flips']['n']} "
        f"(Archer accepts: {summary['flips']['archer_accepts']}, "
        f"Archer rejects: {summary['flips']['archer_rejects']})",
        "",
        "| id | db | gold ORDER BY | legacy | archer | question |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for record in flips:
        q = (record.get("question") or "").replace("|", "\\|")[:90]
        lines.append(
            f"| {record.get('id')} | {record.get('db_id')} | "
            f"{record.get('gold_has_order_by')} | {record['flip']['legacy_ex']} | "
            f"{record['flip']['archer_ex']} | {q} |"
        )
    lines += [
        "",
        "## Selection policy (multi-candidate runs)",
        "",
        f"- Questions with >1 candidate: {pol['n_multi_candidate']}",
        f"- majority vote correct: {pol['vote_correct']}",
        f"- first candidate (any) correct: {pol['first_any_correct']}",
        f"- first valid candidate correct: {pol['first_valid_correct']}",
        "",
    ]
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
