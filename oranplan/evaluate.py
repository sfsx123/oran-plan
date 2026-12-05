"""Execution accuracy (EX) and validity (VA) evaluation."""

from __future__ import annotations

import json
from typing import Any, Dict, Iterable, List

from .data import db_path
from .execution import ExecResult, archer_results_match, execute, results_match


def dedupe_records(records: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep the last record per question id (resume can append retries)."""
    by_id: Dict[str, Dict[str, Any]] = {}
    for record in records:
        key = record.get("id")
        if key is None:
            continue
        by_id[key] = record
    return sorted(by_id.values(), key=lambda r: r.get("id", ""))


def score_record(
    record: Dict[str, Any],
    data_dir: str,
    database_subdir: str = "database",
    timeout: float = 30.0,
) -> Dict[str, Any]:
    result = dict(record)
    db_file = db_path(data_dir, record["db_id"], database_subdir)
    gold = execute(db_file, record.get("gold_sql", ""), timeout=timeout)
    pred = execute(db_file, record.get("selected_sql", ""), timeout=timeout)
    result["exec"] = {
        "va": bool(pred.ok),
        "ex": bool(results_match(gold, pred, ordered=False)),
        "ex_ordered": bool(results_match(gold, pred, ordered=True)),
        "ex_archer": bool(
            archer_results_match(gold, pred, record.get("gold_sql", ""))
        ),
        "gold_ok": bool(gold.ok),
        "pred_error": pred.error,
        "gold_error": gold.error,
    }
    return result


def _bucket() -> Dict[str, int]:
    return {"n": 0, "ex": 0, "ex_ordered": 0, "ex_archer": 0, "va": 0}


def _add(bucket: Dict[str, int], record: Dict[str, Any]) -> None:
    bucket["n"] += 1
    ex = record.get("exec", {})
    bucket["ex"] += int(bool(ex.get("ex")))
    bucket["ex_ordered"] += int(bool(ex.get("ex_ordered")))
    # Legacy runs predate ex_archer; fall back to the positional EX.
    bucket["ex_archer"] += int(bool(ex.get("ex_archer", ex.get("ex"))))
    bucket["va"] += int(bool(ex.get("va")))


def _finalize(bucket: Dict[str, int]) -> Dict[str, Any]:
    n = bucket["n"] or 1
    return {
        "n": bucket["n"],
        "ex": round(100.0 * bucket["ex"] / n, 2),
        "ex_count": bucket["ex"],
        "ex_ordered": round(100.0 * bucket["ex_ordered"] / n, 2),
        "ex_archer": round(100.0 * bucket["ex_archer"] / n, 2),
        "ex_archer_count": bucket["ex_archer"],
        "va": round(100.0 * bucket["va"] / n, 2),
        "va_count": bucket["va"],
    }


def summarize(records: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    records = dedupe_records(records)
    overall = _bucket()
    by_lang: Dict[str, Dict[str, int]] = {}
    by_db: Dict[str, Dict[str, int]] = {}
    by_type: Dict[str, Dict[str, int]] = {}
    for record in records:
        _add(overall, record)
        _add(by_lang.setdefault(record.get("lang", "?"), _bucket()), record)
        _add(by_db.setdefault(record.get("db_id", "?"), _bucket()), record)
        _add(by_type.setdefault(record.get("reasoning_type", "?"), _bucket()), record)
    return {
        "overall": _finalize(overall),
        "by_lang": {k: _finalize(v) for k, v in sorted(by_lang.items())},
        "by_db": {k: _finalize(v) for k, v in sorted(by_db.items())},
        "by_reasoning_type": {k: _finalize(v) for k, v in sorted(by_type.items())},
    }


def load_jsonl(path: str) -> List[Dict[str, Any]]:
    rows = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    return rows


def write_json(path: str, obj: Any) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
        fh.write("\n")


def evaluate_file(
    predictions: str,
    data_dir: str,
    database_subdir: str = "database",
    timeout: float = 30.0,
) -> Dict[str, Any]:
    records = dedupe_records(
        score_record(r, data_dir, database_subdir, timeout) for r in load_jsonl(predictions)
    )
    return {"records": records, "metrics": summarize(records)}
