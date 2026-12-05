"""Dataset loading and preparation for Archer."""

from __future__ import annotations

import glob
import json
import os
import zipfile
from typing import Any, Dict, List, Optional


ARCHER_ZIPS = {
    "en": "en_data.zip",
    "zh": "zh_data.zip",
    "database": "database.zip",
}


def prepare_archer(src_dir: str, dst_dir: Optional[str] = None) -> Dict[str, str]:
    """Extract the Archer zips into a usable directory layout.

    Layout after extraction::

        <dst_dir>/en/{train,dev}.json
        <dst_dir>/zh/{train,dev}.json
        <dst_dir>/database/<db_id>/<db_id>.sqlite
    """
    dst_dir = os.path.abspath(dst_dir or src_dir)
    os.makedirs(dst_dir, exist_ok=True)
    extracted: Dict[str, str] = {}
    for kind, name in ARCHER_ZIPS.items():
        zip_path = os.path.join(src_dir, name)
        if not os.path.exists(zip_path):
            continue
        target = os.path.join(dst_dir, kind if kind in ("en", "zh") else "database")
        os.makedirs(target, exist_ok=True)
        with zipfile.ZipFile(zip_path) as zf:
            zf.extractall(target)
        extracted[kind] = target
    return extracted


def load_split(data_dir: str, lang: str, split: str) -> List[Dict[str, Any]]:
    path = os.path.join(data_dir, lang, f"{split}.json")
    if not os.path.exists(path):
        raise FileNotFoundError(
            f"missing Archer split: {path}. Run `python scripts/prepare_data.py` first."
        )
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    for idx, row in enumerate(data):
        row.setdefault("id", f"{lang}-{split}-{idx:04d}")
        row["lang"] = lang
        row["split"] = split
    return data


def db_path(data_dir: str, db_id: str, database_subdir: str = "database") -> str:
    root = os.path.join(data_dir, database_subdir, db_id)
    for candidate in (
        os.path.join(root, f"{db_id}.sqlite"),
        os.path.join(root, f"{db_id}.db"),
    ):
        if os.path.exists(candidate) and os.path.getsize(candidate) > 0:
            return candidate
    matches = sorted(glob.glob(os.path.join(root, "*.sqlite"))) + sorted(
        glob.glob(os.path.join(root, "*.db"))
    )
    for match in matches:
        if os.path.getsize(match) > 0:
            return match
    raise FileNotFoundError(f"no sqlite database found for {db_id!r} under {root}")
