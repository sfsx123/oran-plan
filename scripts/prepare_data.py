#!/usr/bin/env python3
"""Extract the Archer zips into the configured data directory."""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from oranplan.cli import main  # noqa: E402

if __name__ == "__main__":
    main(["prepare", *sys.argv[1:]])
