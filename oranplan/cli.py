"""Command-line interface for the OraPlan-SQL reproduction."""

from __future__ import annotations

import argparse
import json
import os
from typing import Any, Dict

from .config import load_config
from .data import db_path, prepare_archer
from .evaluate import evaluate_file, write_json
from .meta_prompt import export_failures, refine
from .pipeline import run
from .reanalysis import reanalyze_file
from .schema import SchemaCatalog


def _common(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", default=os.path.join("configs", "default.json"))
    parser.add_argument("--base-url", default=None)
    parser.add_argument("--model", default=None)


def _overrides(args: argparse.Namespace) -> Dict[str, Any]:
    keys = [
        "base_url",
        "model",
        "workers",
        "num_plans",
        "temperature_planner",
        "temperature_sql",
        "top_k_tables_planner",
        "top_k_tables_sql",
        "top_k_icl",
        "sample_rows",
        "majority_vote",
        "data_dir",
        "retriever",
        "embedding_model",
        "embedding_device",
        "embedding_cache_dir",
        "planner_guidelines",
        "planner_system",
        "mode",
        "use_guidelines",
        "use_entity_linking",
        "sql_include_question",
        "icl_exclude_db",
        "max_tokens_guidelines",
        "meta_max_items_per_cluster",
    ]
    out = {}
    for key in keys:
        value = getattr(args, key, None)
        if value is not None:
            out[key] = value
    return out


def cmd_prepare(args: argparse.Namespace) -> None:
    cfg = load_config(args.config)
    src = args.src or cfg["data_dir"]
    dst = args.dst or cfg["data_dir"]
    extracted = prepare_archer(src, dst)
    print(json.dumps({"source": src, "destination": dst, "extracted": extracted}, indent=2))


def cmd_run(args: argparse.Namespace) -> None:
    cfg = load_config(args.config, _overrides(args))
    result = run(
        cfg,
        lang=args.lang,
        split=args.split,
        limit=args.limit,
        run_dir=args.run_dir,
        resume=args.resume,
        db=args.db,
        per_db=args.per_db,
    )
    print(json.dumps(result["metrics"], ensure_ascii=False, indent=2))


def cmd_evaluate(args: argparse.Namespace) -> None:
    cfg = load_config(args.config, _overrides(args))
    result = evaluate_file(
        args.predictions,
        cfg["data_dir"],
        cfg.get("database_subdir", "database"),
        cfg.get("execution_timeout", 30),
    )
    if args.output:
        write_json(args.output, result["metrics"])
    print(json.dumps(result["metrics"], ensure_ascii=False, indent=2))


def cmd_meta_refine(args: argparse.Namespace) -> None:
    cfg = load_config(args.config, _overrides(args))
    summary = refine(cfg, args.failures, args.output, existing_path=args.existing)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def cmd_export_failures(args: argparse.Namespace) -> None:
    stages = None
    if args.stages:
        stages = [s.strip() for s in args.stages.split(",") if s.strip()]
    count = export_failures(
        args.predictions, args.output, mode=args.mode, db=args.db, stages=stages
    )
    print(json.dumps({"failures": count, "output": os.path.abspath(args.output)}, indent=2))


def cmd_reanalyze(args: argparse.Namespace) -> None:
    cfg = load_config(args.config, _overrides(args))
    summary = reanalyze_file(
        args.predictions,
        cfg["data_dir"],
        args.output_dir,
        cfg.get("database_subdir", "database"),
        cfg.get("execution_timeout", 30),
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def cmd_schema(args: argparse.Namespace) -> None:
    cfg = load_config(args.config, _overrides(args))
    catalog = SchemaCatalog(
        cfg["data_dir"], cfg.get("database_subdir", "database"), cfg.get("sample_rows", 3)
    )
    schema = catalog.get(args.db)
    if args.table:
        table = schema.table(args.table)
        if not table:
            raise SystemExit(f"table not found: {args.table}")
        print(schema.format_table(table, sample_rows=args.sample_rows))
    else:
        print(schema.format_schema(sample_rows=args.sample_rows))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oranplan", description="OraPlan-SQL reproduction")
    sub = parser.add_subparsers(dest="command", required=True)

    p_prepare = sub.add_parser("prepare", help="extract Archer zips")
    p_prepare.add_argument("--config", default=os.path.join("configs", "default.json"))
    p_prepare.add_argument("--src", default=None)
    p_prepare.add_argument("--dst", default=None)
    p_prepare.set_defaults(func=cmd_prepare)

    p_run = sub.add_parser("run", help="run the full pipeline")
    _common(p_run)
    p_run.add_argument("--lang", choices=["en", "zh"], default="en")
    p_run.add_argument("--split", default="dev")
    p_run.add_argument("--limit", type=int, default=None)
    p_run.add_argument("--run-dir", default=None)
    p_run.add_argument("--resume", action="store_true")
    p_run.add_argument("--workers", type=int, default=None)
    p_run.add_argument("--num-plans", type=int, default=None)
    p_run.add_argument("--temperature-planner", type=float, default=None)
    p_run.add_argument("--temperature-sql", type=float, default=None)
    p_run.add_argument("--top-k-tables-planner", type=int, default=None)
    p_run.add_argument("--top-k-tables-sql", type=int, default=None)
    p_run.add_argument("--top-k-icl", type=int, default=None)
    p_run.add_argument("--sample-rows", type=int, default=None)
    p_run.add_argument("--data-dir", default=None)
    p_run.add_argument("--db", default=None)
    p_run.add_argument("--per-db", type=int, default=None)
    p_run.add_argument("--retriever", choices=["tfidf", "embedding"], default=None)
    p_run.add_argument("--embedding-model", default=None)
    p_run.add_argument("--embedding-device", default=None)
    p_run.add_argument("--embedding-cache-dir", default=None)
    p_run.add_argument("--planner-guidelines", default=None)
    p_run.add_argument("--planner-system", default=None)
    p_run.add_argument("--mode", choices=["pipeline", "direct"], default=None)
    p_run.add_argument("--use-guidelines", action=argparse.BooleanOptionalAction, default=None)
    p_run.add_argument(
        "--use-entity-linking", action=argparse.BooleanOptionalAction, default=None
    )
    p_run.add_argument(
        "--sql-include-question", action=argparse.BooleanOptionalAction, default=None
    )
    p_run.add_argument(
        "--icl-exclude-db", action=argparse.BooleanOptionalAction, default=None
    )
    p_run.add_argument("--no-majority-vote", dest="majority_vote", action="store_false", default=None)
    p_run.set_defaults(func=cmd_run)

    p_eval = sub.add_parser("evaluate", help="score a predictions.jsonl")
    _common(p_eval)
    p_eval.add_argument("--predictions", required=True)
    p_eval.add_argument("--output", default=None)
    p_eval.set_defaults(func=cmd_evaluate)

    p_meta = sub.add_parser("meta-refine", help="distill planner guidelines from failures")
    _common(p_meta)
    p_meta.add_argument("--failures", required=True)
    p_meta.add_argument("--output", required=True)
    p_meta.add_argument("--existing", default=None)
    p_meta.add_argument(
        "--max-items-per-cluster",
        dest="meta_max_items_per_cluster",
        type=int,
        default=None,
    )
    p_meta.add_argument("--max-tokens-guidelines", type=int, default=None)
    p_meta.set_defaults(func=cmd_meta_refine)

    p_fail = sub.add_parser("export-failures", help="build failures.jsonl from predictions")
    p_fail.add_argument("--predictions", required=True)
    p_fail.add_argument("--output", required=True)
    p_fail.add_argument("--mode", choices=["ex", "va", "all"], default="ex")
    p_fail.add_argument("--db", default=None)
    p_fail.add_argument("--stages", default=None, help="comma-separated failure stages")
    p_fail.set_defaults(func=cmd_export_failures)

    p_re = sub.add_parser("reanalyze", help="re-score saved predictions with Archer EX")
    _common(p_re)
    p_re.add_argument("--predictions", required=True)
    p_re.add_argument("--output-dir", required=True)
    p_re.set_defaults(func=cmd_reanalyze)

    p_schema = sub.add_parser("schema", help="print a database schema")
    _common(p_schema)
    p_schema.add_argument("--db", required=True)
    p_schema.add_argument("--table", default=None)
    p_schema.add_argument("--sample-rows", type=int, default=3)
    p_schema.set_defaults(func=cmd_schema)

    return parser


def main(argv: Any = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
