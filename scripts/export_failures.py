#!/usr/bin/env python3
"""Build a failures.jsonl from a predictions.jsonl for meta-prompting."""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from oranplan.cli import main  # noqa: E402

if __name__ == "__main__":
    main(["export-failures", *sys.argv[1:]])
