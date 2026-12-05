"""SQL execution, result normalization, and execution-based comparison."""

from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Any, List, Optional, Sequence, Tuple


@dataclass
class ExecResult:
    ok: bool
    columns: List[str] = field(default_factory=list)
    rows: List[Tuple[Any, ...]] = field(default_factory=list)
    error: Optional[str] = None
    elapsed: float = 0.0


def execute(db_file: str, sql: str, timeout: float = 30.0) -> ExecResult:
    sql = (sql or "").strip()
    if not sql:
        return ExecResult(ok=False, error="empty SQL")
    start = time.time()
    try:
        con = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True, timeout=timeout)
    except sqlite3.Error as exc:
        return ExecResult(ok=False, error=f"connect failed: {exc}")

    def _abort() -> int:
        return 1 if (time.time() - start) > timeout else 0

    try:
        con.set_progress_handler(_abort, 100000)
        cur = con.execute(sql)
        columns = [d[0] for d in (cur.description or [])]
        rows = cur.fetchall()
        return ExecResult(ok=True, columns=columns, rows=rows, elapsed=time.time() - start)
    except Exception as exc:  # noqa: BLE001 - any DB error is a validity failure
        return ExecResult(ok=False, error=str(exc), elapsed=time.time() - start)
    finally:
        con.close()


def canonical_cell(value: Any) -> str:
    if value is None:
        return "\x00NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        f = float(value)
        if math.isnan(f):
            return "nan"
        if math.isinf(f):
            return "inf" if f > 0 else "-inf"
        if f == int(f) and abs(f) < 1e18:
            return str(int(f))
        return f"{f:.10g}"
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    return str(value).strip()


def canonical_rows(rows: Sequence[Sequence[Any]], ordered: bool = False) -> List[Tuple[str, ...]]:
    canon = [tuple(canonical_cell(v) for v in row) for row in rows]
    if not ordered:
        canon.sort()
    return canon


def result_signature(result: ExecResult, ordered: bool = False) -> Optional[Tuple[Tuple[str, ...], ...]]:
    if not result.ok:
        return None
    return tuple(canonical_rows(result.rows, ordered=ordered))


def _cells_equal(a: Any, b: Any) -> bool:
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool):
        return canonical_cell(a) == canonical_cell(b)
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-6)
    if isinstance(a, bytes):
        a = a.decode("utf-8", "replace")
    if isinstance(b, bytes):
        b = b.decode("utf-8", "replace")
    return str(a).strip() == str(b).strip()


def _rows_equal(a: Sequence[Any], b: Sequence[Any]) -> bool:
    return len(a) == len(b) and all(_cells_equal(x, y) for x, y in zip(a, b))


def results_match(gold: ExecResult, pred: ExecResult, ordered: bool = False) -> bool:
    if not gold.ok or not pred.ok:
        return False
    ga, pa = list(gold.rows), list(pred.rows)
    if len(ga) != len(pa):
        return False
    if any(len(x) != len(y) for x, y in zip(ga, pa)):
        return False
    if ordered:
        return all(_rows_equal(x, y) for x, y in zip(ga, pa))
    gold_sorted = sorted(ga, key=lambda r: tuple(canonical_cell(v) for v in r))
    pred_sorted = sorted(pa, key=lambda r: tuple(canonical_cell(v) for v in r))
    return all(_rows_equal(x, y) for x, y in zip(gold_sorted, pred_sorted))
