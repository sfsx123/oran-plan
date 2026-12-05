"""End-to-end OraPlan-SQL reproduction pipeline."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional

from .config import read_prompt
from .data import db_path, load_split
from .evaluate import dedupe_records, summarize, write_json
from .execution import (
    ExecResult,
    archer_results_match,
    execute,
    has_outer_order_by,
    result_signature,
    results_match,
)
from .llm import LLMClient
from .planner import Planner
from .prompts import (
    compose_planner_system,
    compose_sql_direct_system,
    compose_sql_system,
    format_icl,
)
from .retrieval import ICLRetriever, SchemaRetriever
from .schema import SchemaCatalog
from .sql_agent import SQLAgent


def _log(message: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}", flush=True)


def _sig_hash(result: ExecResult) -> Optional[str]:
    sig = result_signature(result)
    if sig is None:
        return None
    return hashlib.md5(repr(sig).encode("utf-8")).hexdigest()


class Runner:
    def __init__(self, cfg: Dict[str, Any], lang: str, split: str):
        self.cfg = cfg
        self.lang = lang
        self.split = split
        self.client = LLMClient(cfg)
        self.planner = Planner(cfg, self.client)
        self.sql_agent = SQLAgent(cfg, self.client)
        self.mode = cfg.get("mode", "pipeline")
        self.icl_exclude_db = cfg.get("icl_exclude_db", False)
        self.catalog = SchemaCatalog(
            cfg["data_dir"], cfg.get("database_subdir", "database"), cfg.get("sample_rows", 3)
        )
        train = load_split(cfg["data_dir"], lang, "train")
        self.retriever_kind = cfg.get("retriever", "tfidf")
        self.embedder = None
        if self.retriever_kind == "embedding":
            from .embeddings import LocalEmbedder

            model_path = cfg.get("embedding_model") or (
                cfg.get("embedding_model_en") if lang == "en" else cfg.get("embedding_model_zh")
            )
            if not model_path:
                raise ValueError("retriever=embedding requires embedding_model(_en/_zh)")
            device = cfg.get("embedding_device", "cpu")
            _log(f"loading embedding model {model_path} on {device}")
            try:
                self.embedder = LocalEmbedder(
                    model_path,
                    device=device,
                    batch_size=cfg.get("embedding_batch_size", 32),
                    max_length=cfg.get("embedding_max_length", 512),
                    cache_dir=cfg.get("embedding_cache_dir"),
                )
            except Exception as exc:  # noqa: BLE001 - usually CUDA OOM
                if device != "cpu":
                    _log(f"embedding model failed on {device} ({exc}); falling back to cpu")
                    self.embedder = LocalEmbedder(
                        model_path,
                        device="cpu",
                        batch_size=cfg.get("embedding_batch_size", 32),
                        max_length=cfg.get("embedding_max_length", 512),
                        cache_dir=cfg.get("embedding_cache_dir"),
                    )
                else:
                    raise
            _log(f"embedding model ready ({self.embedder.slug}, dim={self.embedder.dim})")
        ns = f"icl-{lang}-{self.embedder.slug}" if self.embedder else None
        self.icl = ICLRetriever(train, embedder=self.embedder, namespace=ns)
        self.guidelines = read_prompt(cfg, "planner_guidelines") if cfg.get("use_guidelines", True) else ""
        self.entity_linking = (
            read_prompt(cfg, "entity_linking") if cfg.get("use_entity_linking", True) else ""
        )
        self._schema_retrievers: Dict[str, SchemaRetriever] = {}
        self._lock = threading.Lock()

    def _schema_retriever(self, db_id: str) -> SchemaRetriever:
        with self._lock:
            if db_id not in self._schema_retrievers:
                ns = f"schema-{self.embedder.slug}-{db_id}" if self.embedder else None
                self._schema_retrievers[db_id] = SchemaRetriever(
                    self.catalog.get(db_id), embedder=self.embedder, namespace=ns
                )
            return self._schema_retrievers[db_id]

    def _tables(self, db_id: str, question: str, k: int) -> List[str]:
        schema = self.catalog.get(db_id)
        tables = self._schema_retriever(db_id).retrieve(question, k)
        if self.cfg.get("expand_foreign_keys"):
            tables = schema.expand_foreign_keys(tables)
        return tables

    def _sql_system(
        self,
        schema,
        question: str,
        db_id: str,
        sql_tables: List[str],
        record_id: Optional[str] = None,
    ) -> tuple[str, List[Dict[str, Any]]]:
        examples = self.icl.retrieve(
            question,
            self.cfg["top_k_icl"],
            prefer_db=None if self.icl_exclude_db else db_id,
            exclude_db=db_id if self.icl_exclude_db else None,
            exclude_id=record_id,
        )
        samples = self.cfg.get("sample_rows", 3)
        schema_text = schema.format_schema(sql_tables, sample_rows=samples)
        compose = (
            compose_sql_direct_system if self.mode == "direct" else compose_sql_system
        )
        system = compose(self.cfg, schema_text, format_icl(examples))
        max_chars = self.cfg.get("max_prompt_chars", 45000)
        while len(system) > max_chars and examples:
            examples = examples[:-1]
            system = compose(self.cfg, schema_text, format_icl(examples))
        if len(system) > max_chars:
            schema_text = schema.format_schema(sql_tables, sample_rows=0)
            system = compose(self.cfg, schema_text, format_icl(examples))
        return system, examples

    def process(self, record: Dict[str, Any]) -> Dict[str, Any]:
        db_id = record["db_id"]
        question = record["question"]
        record_id = record.get("id")
        schema = self.catalog.get(db_id)
        db_file = db_path(self.cfg["data_dir"], db_id, self.cfg.get("database_subdir", "database"))
        timeout = self.cfg.get("execution_timeout", 30)

        gold = execute(db_file, record["query"], timeout=timeout)
        gold_has_order = has_outer_order_by(record["query"])

        planner_tables: List[str] = []
        plans: List[str] = []
        if self.mode == "direct":
            plan_variants = [""]
        else:
            planner_tables = self._tables(
                db_id, question, self.cfg["top_k_tables_planner"]
            )
            planner_schema_text = schema.format_schema(
                planner_tables, sample_rows=self.cfg.get("sample_rows", 3)
            )
            planner_system = compose_planner_system(
                self.cfg, planner_schema_text, self.guidelines, self.entity_linking
            )
            max_chars = self.cfg.get("max_prompt_chars", 45000)
            if len(planner_system) > max_chars:
                planner_schema_text = schema.format_schema(planner_tables, sample_rows=0)
                planner_system = compose_planner_system(
                    self.cfg, planner_schema_text, self.guidelines, self.entity_linking
                )
            num_plans = (
                self.cfg.get("num_plans", 1)
                if self.cfg.get("majority_vote", True)
                else 1
            )
            plans = self.planner.generate(
                planner_system,
                question,
                n=num_plans,
                temperature=self.cfg["temperature_planner"],
            )
            plan_variants = plans

        sql_tables = self._tables(db_id, question, self.cfg["top_k_tables_sql"])
        sql_system, examples = self._sql_system(
            schema, question, db_id, sql_tables, record_id
        )

        candidates: List[Dict[str, Any]] = []
        for plan in plan_variants:
            try:
                if self.mode == "direct":
                    sql = self.sql_agent.generate_direct(sql_system, question)
                else:
                    sql = self.sql_agent.generate(sql_system, question, plan)
            except Exception as exc:  # noqa: BLE001
                candidates.append(
                    {
                        "plan": plan,
                        "sql": "",
                        "valid": False,
                        "error": f"generation failed: {exc}",
                        "result_hash": None,
                        "n_rows": None,
                        "archer_correct": False,
                    }
                )
                continue
            result = execute(db_file, sql, timeout=timeout)
            candidates.append(
                {
                    "plan": plan,
                    "sql": sql,
                    "valid": bool(result.ok),
                    "error": result.error,
                    "result_hash": _sig_hash(result),
                    "n_rows": len(result.rows) if result.ok else None,
                    "archer_correct": bool(
                        archer_results_match(gold, result, record["query"])
                    )
                    if result.ok
                    else False,
                }
            )

        executed = [c for c in candidates if c["valid"]]
        vote_counts: Dict[str, int] = {}
        if self.cfg.get("majority_vote", True) and executed:
            counts = Counter(c["result_hash"] for c in executed)
            vote_counts = dict(counts)
            best_sig, _ = counts.most_common(1)[0]
            selected = next(c for c in candidates if c.get("result_hash") == best_sig)
            selection = "majority_vote"
        elif executed:
            selected = executed[0]
            selection = "first_valid"
        elif candidates:
            selected = candidates[0]
            selection = "no_valid_sql"
        else:
            selected = {"sql": "", "valid": False, "error": "no plan generated"}
            selection = "no_plan"

        selected_index = next(
            (i for i, cand in enumerate(candidates) if cand is selected), -1
        )
        selected_plan = selected.get("plan", "") if selected_index >= 0 else ""

        pred = execute(db_file, selected.get("sql", ""), timeout=timeout)

        out = {
            "id": record["id"],
            "lang": self.lang,
            "split": self.split,
            "db_id": db_id,
            "question": question,
            "gold_sql": record["query"],
            "reasoning_type": record.get("reasoning_type", ""),
            "commonsense_knowledge": record.get("commonsense_knowledge", ""),
            "mode": self.mode,
            "planner_tables": planner_tables,
            "sql_tables": sql_tables,
            "icl_ids": [ex.get("id") for ex in examples],
            "plans": plans,
            "candidates": candidates,
            "selected_sql": selected.get("sql", ""),
            "selected_plan": selected_plan,
            "selected_index": selected_index,
            "selection": selection,
            "vote_counts": vote_counts,
            "gold_has_order_by": gold_has_order,
            "exec": {
                "va": bool(pred.ok),
                "ex": bool(results_match(gold, pred, ordered=False)),
                "ex_ordered": bool(results_match(gold, pred, ordered=True)),
                "ex_archer": bool(archer_results_match(gold, pred, record["query"])),
                "gold_ok": bool(gold.ok),
                "gold_error": gold.error,
                "pred_error": pred.error,
            },
        }
        return out


def _load_done(path: str) -> set:
    done = set()
    if not os.path.exists(path):
        return done
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            # Do not treat transient pipeline errors as completed, so --resume
            # retries them instead of silently keeping a failed prediction.
            if record.get("selection") == "error" or record.get("error"):
                continue
            done.add(record["id"])
    return done


def run(
    cfg: Dict[str, Any],
    lang: str,
    split: str,
    limit: Optional[int] = None,
    run_dir: Optional[str] = None,
    resume: bool = False,
    db: Optional[str] = None,
    per_db: Optional[int] = None,
) -> Dict[str, Any]:
    run_dir = run_dir or os.path.join(cfg.get("run_root", "runs"), f"{lang}-{split}")
    os.makedirs(run_dir, exist_ok=True)
    pred_path = os.path.join(run_dir, "predictions.jsonl")
    records = load_split(cfg["data_dir"], lang, split)
    if db:
        records = [r for r in records if r["db_id"] == db]
    if per_db:
        seen: Dict[str, int] = {}
        sampled = []
        for record in records:
            count = seen.get(record["db_id"], 0)
            if count < per_db:
                sampled.append(record)
                seen[record["db_id"]] = count + 1
        records = sampled
    if limit is not None:
        records = records[:limit]

    done = _load_done(pred_path) if resume else set()
    pending = [r for r in records if r["id"] not in done]
    _log(f"{lang}/{split}: {len(records)} questions, {len(done)} already done, {len(pending)} pending")

    write_json(
        os.path.join(run_dir, "run_config.json"),
        {"lang": lang, "split": split, "db": db, "per_db": per_db, "config": cfg},
    )

    mode = "a" if resume else "w"
    lock = threading.Lock()
    t0 = time.time()
    completed = 0
    with open(pred_path, mode, encoding="utf-8") as out_fh:
        runner = Runner(cfg, lang, split)
        workers = max(1, int(cfg.get("workers", 1)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(runner.process, record): record for record in pending}
            for future in as_completed(futures):
                record = futures[future]
                try:
                    result = future.result()
                except Exception as exc:  # noqa: BLE001
                    result = {
                        "id": record["id"],
                        "lang": lang,
                        "split": split,
                        "db_id": record.get("db_id", ""),
                        "question": record.get("question", ""),
                        "gold_sql": record.get("query", ""),
                        "reasoning_type": record.get("reasoning_type", ""),
                        "commonsense_knowledge": record.get("commonsense_knowledge", ""),
                        "selected_sql": "",
                        "plans": [],
                        "candidates": [],
                        "selection": "error",
                        "error": str(exc),
                        "exec": {
                            "va": False,
                            "ex": False,
                            "ex_ordered": False,
                            "ex_archer": False,
                            "gold_ok": False,
                        },
                    }
                with lock:
                    out_fh.write(json.dumps(result, ensure_ascii=False) + "\n")
                    out_fh.flush()
                completed += 1
                _log(
                    f"[{completed}/{len(pending)}] {result['id']} db={result.get('db_id')} "
                    f"ex={result.get('exec', {}).get('ex')} va={result.get('exec', {}).get('va')} "
                    f"({time.time() - t0:.0f}s)"
                )

    all_records = dedupe_records(
        json.loads(line) for line in open(pred_path, encoding="utf-8") if line.strip()
    )
    tmp = pred_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        for rec in all_records:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.replace(tmp, pred_path)

    metrics = summarize(all_records)
    write_json(os.path.join(run_dir, "metrics.json"), metrics)
    _write_markdown(os.path.join(run_dir, "metrics.md"), lang, split, metrics)
    _log(f"done in {time.time() - t0:.0f}s -> {run_dir}")
    return {"run_dir": run_dir, "metrics": metrics, "records": len(all_records)}


def _write_markdown(path: str, lang: str, split: str, metrics: Dict[str, Any]) -> None:
    o = metrics["overall"]
    lines = [
        f"# OraPlan-SQL reproduction: {lang}/{split}",
        "",
        f"- Questions: {o['n']}",
        f"- Archer EX: **{o.get('ex_archer', o['ex'])}%** "
        f"({o.get('ex_archer_count', o['ex_count'])}/{o['n']})",
        f"- Legacy positional EX: {o['ex']}% ({o['ex_count']}/{o['n']})",
        f"- Ordered EX: {o['ex_ordered']}%",
        f"- SQL validity (VA): **{o['va']}%** ({o['va_count']}/{o['n']})",
        "",
        "## By database",
        "",
        "| db | n | EX % | VA % |",
        "| --- | --- | --- | --- |",
    ]
    for db, m in metrics["by_db"].items():
        lines.append(f"| {db} | {m['n']} | {m['ex']} | {m['va']} |")
    lines += ["", "## By reasoning type", "", "| type | n | EX % | VA % |", "| --- | --- | --- | --- |"]
    for typ, m in metrics["by_reasoning_type"].items():
        lines.append(f"| {typ} | {m['n']} | {m['ex']} | {m['va']} |")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
