#!/usr/bin/env python3
"""Collect metrics.json files under runs/ into runs/RESULTS.md."""

import glob
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    os.chdir(ROOT)
    paths = sorted(glob.glob("runs/**/metrics.json", recursive=True))
    reanalyzed = {
        os.path.dirname(os.path.dirname(p))
        for p in paths
        if os.path.basename(os.path.dirname(p)) == "reanalysis"
    }
    rows = []
    for path in paths:
        run_dir = os.path.dirname(path)
        if any(part.startswith("smoke") for part in run_dir.split(os.sep)):
            continue
        # If a run was re-scored, show only the Archer version.
        if run_dir in reanalyzed and os.path.basename(run_dir) != "reanalysis":
            continue
        try:
            data = json.load(open(path, encoding="utf-8"))
            overall = data["overall"]
        except Exception:
            continue
        rows.append((run_dir, overall))
    lines = [
        "# OraPlan-SQL reproduction results",
        "",
        "| run | n | Archer EX % | legacy EX % | ordered EX % | VA % |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for run_dir, o in rows:
        archer = o.get("ex_archer") if "ex_archer_count" in o else "—"
        lines.append(
            f"| {run_dir} | {o['n']} | {archer} | "
            f"{o['ex']} | {o['ex_ordered']} | {o['va']} |"
        )
    out = os.path.join("runs", "RESULTS.md")
    with open(out, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
