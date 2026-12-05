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


def has_outer_order_by(sql: str) -> bool:
    """True if the statement has an ORDER BY at parenthesis depth 0.

    This follows the Archer paper's "outermost ORDER BY" check: ORDER BY inside
    subqueries, CTEs, or window functions does not count.
    """
    s = sql or ""
    depth = 0
    i = 0
    n = len(s)
    in_single = in_double = in_backtick = in_bracket = False
    top_words: List[str] = []
    while i < n:
        ch = s[i]
        if in_single:
            if ch == "'":
                if i + 1 < n and s[i + 1] == "'":
                    i += 2
                    continue
                in_single = False
            i += 1
            continue
        if in_double:
            if ch == '"':
                if i + 1 < n and s[i + 1] == '"':
                    i += 2
                    continue
                in_double = False
            i += 1
            continue
        if in_backtick:
            if ch == "`":
                in_backtick = False
            i += 1
            continue
        if in_bracket:
            if ch == "]":
                in_bracket = False
            i += 1
            continue
        if s.startswith("--", i):
            j = s.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if s.startswith("/*", i):
            j = s.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if ch == "'":
            in_single = True
            i += 1
            continue
        if ch == '"':
            in_double = True
            i += 1
            continue
        if ch == "`":
            in_backtick = True
            i += 1
            continue
        if ch == "[":
            in_bracket = True
            i += 1
            continue
        if ch == "(":
            depth += 1
            i += 1
            continue
        if ch == ")":
            depth = max(0, depth - 1)
            i += 1
            continue
        if ch.isalpha() or ch == "_":
            j = i
            while j < n and (s[j].isalnum() or s[j] == "_"):
                j += 1
            if depth == 0:
                top_words.append(s[i:j].lower())
            i = j
            continue
        i += 1
    return any(a == "order" and b == "by" for a, b in zip(top_words, top_words[1:]))


def _canon_rows(rows: Sequence[Sequence[Any]]) -> List[Tuple[str, ...]]:
    return [tuple(canonical_cell(v) for v in row) for row in rows]


def _column_multiset(rows: Sequence[Sequence[str]]) -> "Counter":
    from collections import Counter

    ncols = len(rows[0]) if rows else 0
    return Counter(tuple(row[j] for row in rows) for j in range(ncols))


def archer_results_match(
    gold: ExecResult,
    pred: ExecResult,
    gold_sql: str,
    max_perm_cols: int = 8,
) -> bool:
    """Execution match following Archer Algorithm 1 (Appendix B).

    - exact equality first;
    - different row/column counts -> False;
    - if the gold SQL has an outermost ORDER BY, row order is preserved and
      columns may be permuted (compare column-vector multisets);
    - otherwise both row order and column order are free, implemented as a
      consistent column permutation over row multisets (falling back to the
      paper's row/column frequency check for very wide results).
    """
    from collections import Counter
    from itertools import permutations

    if not gold.ok or not pred.ok:
        return False
    g_rows = list(gold.rows)
    p_rows = list(pred.rows)
    # Algorithm 1 line 8: exact match wins (this also covers two empty results).
    if results_match(gold, pred, ordered=True):
        return True
    g_cols = len(gold.columns) or (len(g_rows[0]) if g_rows else 0)
    p_cols = len(pred.columns) or (len(p_rows[0]) if p_rows else 0)
    if len(g_rows) != len(p_rows) or g_cols != p_cols:
        return False
    if g_cols == 0:
        return len(g_rows) == len(p_rows)
    g_canon = _canon_rows(g_rows)
    p_canon = _canon_rows(p_rows)

    if has_outer_order_by(gold_sql):
        # row order fixed; column order free => compare column-vector multisets
        return _column_multiset(g_canon) == _column_multiset(p_canon)

    gold_rows = Counter(g_canon)
    if g_cols <= max_perm_cols:
        # Necessary condition: column value-multisets must be matchable.
        gold_col_shapes = Counter(tuple(sorted(col)) for col in zip(*g_canon))
        pred_col_shapes = Counter(tuple(sorted(col)) for col in zip(*p_canon))
        if gold_col_shapes != pred_col_shapes:
            return False
        for perm in permutations(range(g_cols)):
            if Counter(tuple(row[i] for i in perm) for row in p_canon) == gold_rows:
                return True
        return False

    # Wide result fallback: the paper's row/column frequency check.
    gold_rows_sorted = Counter(tuple(sorted(row)) for row in g_canon)
    pred_rows_sorted = Counter(tuple(sorted(row)) for row in p_canon)
    gold_cols_sorted = Counter(
        tuple(sorted(row[j] for row in g_canon)) for j in range(g_cols)
    )
    pred_cols_sorted = Counter(
        tuple(sorted(row[j] for row in p_canon)) for j in range(p_cols)
    )
    return gold_rows_sorted == pred_rows_sorted and gold_cols_sorted == pred_cols_sorted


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
