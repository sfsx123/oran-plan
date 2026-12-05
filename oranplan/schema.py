"""SQLite schema introspection and prompt-friendly formatting."""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from .data import db_path


def quote_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _short(value: Any, limit: int = 80) -> str:
    if value is None:
        return "NULL"
    if isinstance(value, bytes):
        value = value.decode("utf-8", "replace")
    text = str(value)
    if len(text) > limit:
        text = text[:limit] + "..."
    return text


@dataclass
class Table:
    name: str
    columns: List[Dict[str, Any]] = field(default_factory=list)
    foreign_keys: List[Dict[str, Any]] = field(default_factory=list)
    sample_rows: List[Sequence[Any]] = field(default_factory=list)


@dataclass
class DatabaseSchema:
    db_id: str
    path: str
    tables: List[Table] = field(default_factory=list)

    @property
    def table_names(self) -> List[str]:
        return [t.name for t in self.tables]

    def table(self, name: str) -> Optional[Table]:
        for tbl in self.tables:
            if tbl.name == name:
                return tbl
        return None

    def table_doc(self, table: Table) -> str:
        cols = ", ".join(f"{c['name']} {c['type'] or 'ANY'}" for c in table.columns)
        values: List[str] = []
        for row in table.sample_rows:
            values.extend(_short(v) for v in row)
        text = f"table {table.name}: {cols}."
        if values:
            text += " sample values: " + ", ".join(values) + "."
        return text

    def format_table(self, table: Table, sample_rows: int = 3) -> str:
        lines = [f"TABLE {table.name} ("]
        for col in table.columns:
            parts = [f"  {col['name']} {col['type'] or 'ANY'}"]
            flags = []
            if col.get("pk"):
                flags.append("PRIMARY KEY")
            if col.get("notnull"):
                flags.append("NOT NULL")
            if flags:
                parts.append("[" + ", ".join(flags) + "]")
            lines.append(" ".join(parts))
        lines.append(")")
        for fk in table.foreign_keys:
            lines.append(
                "  FOREIGN KEY ({}) REFERENCES {} ({})".format(
                    fk["from"], fk["table"], fk["to"]
                )
            )
        if sample_rows > 0 and table.sample_rows:
            lines.append(f"  -- sample rows ({table.name}):")
            for row in table.sample_rows[:sample_rows]:
                lines.append("  " + ", ".join(_short(v) for v in row))
        return "\n".join(lines)

    def format_schema(self, table_names: Optional[Sequence[str]] = None, sample_rows: int = 3) -> str:
        names = list(table_names) if table_names is not None else self.table_names
        wanted = set(names)
        blocks = []
        for table in self.tables:
            if table.name in wanted:
                blocks.append(self.format_table(table, sample_rows=sample_rows))
        return "\n\n".join(blocks)

    def expand_foreign_keys(self, table_names: Sequence[str]) -> List[str]:
        ordered = list(dict.fromkeys(table_names))
        seen = set(ordered)
        for name in list(ordered):
            table = self.table(name)
            if not table:
                continue
            for fk in table.foreign_keys:
                if fk["table"] not in seen:
                    seen.add(fk["table"])
                    ordered.append(fk["table"])
        return ordered


def introspect(db_file: str, db_id: str, sample_rows: int = 3) -> DatabaseSchema:
    con = sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)
    try:
        table_names = [
            r[0]
            for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY rowid"
            ).fetchall()
        ]
        tables: List[Table] = []
        for name in table_names:
            columns = []
            for row in con.execute(f"PRAGMA table_info({quote_ident(name)})").fetchall():
                columns.append(
                    {
                        "cid": row[0],
                        "name": row[1],
                        "type": row[2] or "",
                        "notnull": bool(row[3]),
                        "default": row[4],
                        "pk": bool(row[5]),
                    }
                )
            foreign_keys = []
            for row in con.execute(f"PRAGMA foreign_key_list({quote_ident(name)})").fetchall():
                # id, seq, table, from, to, on_update, on_delete, match
                foreign_keys.append(
                    {"table": row[2], "from": row[3], "to": row[4]}
                )
            samples: List[Sequence[Any]] = []
            if sample_rows > 0:
                try:
                    samples = con.execute(
                        f"SELECT * FROM {quote_ident(name)} LIMIT {int(sample_rows)}"
                    ).fetchall()
                except sqlite3.Error:
                    samples = []
            tables.append(
                Table(
                    name=name,
                    columns=columns,
                    foreign_keys=foreign_keys,
                    sample_rows=samples,
                )
            )
        return DatabaseSchema(db_id=db_id, path=db_file, tables=tables)
    finally:
        con.close()


class SchemaCatalog:
    """Lazily introspects and caches one DatabaseSchema per db_id."""

    def __init__(self, data_dir: str, database_subdir: str = "database", sample_rows: int = 3):
        self.data_dir = data_dir
        self.database_subdir = database_subdir
        self.sample_rows = sample_rows
        self._cache: Dict[str, DatabaseSchema] = {}
        self._lock = threading.Lock()

    def get(self, db_id: str) -> DatabaseSchema:
        with self._lock:
            if db_id not in self._cache:
                path = db_path(self.data_dir, db_id, self.database_subdir)
                self._cache[db_id] = introspect(path, db_id, sample_rows=self.sample_rows)
            return self._cache[db_id]
