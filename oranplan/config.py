"""Configuration loading and path resolution for the OraPlan-SQL reproduction."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULTS: Dict[str, Any] = {
    "base_url": "http://127.0.0.1:8013/v1",
    "model": "Qwen3.8-27B",
    "api_key": "",
    "enable_thinking": False,
    "request_timeout": 300,
    "max_retries": 4,
    "temperature_planner": 0.7,
    "temperature_sql": 0.0,
    "top_p": 0.95,
    "max_tokens_plan": 1024,
    "max_tokens_sql": 1024,
    "num_plans": 3,
    "majority_vote": True,
    "top_k_tables_planner": 8,
    "top_k_tables_sql": 5,
    "top_k_icl": 5,
    "sample_rows": 3,
    "expand_foreign_keys": False,
    "data_dir": PROJECT_ROOT,
    "database_subdir": "database",
    "prompt_dir": "prompts",
    "mode": "pipeline",
    "planner_system": "planner_system.txt",
    "planner_guidelines": "planner_guidelines.md",
    "entity_linking": "entity_linking.md",
    "sql_agent_system": "sql_agent_system.txt",
    "sql_direct_system": "sql_direct_system.txt",
    "use_guidelines": True,
    "use_entity_linking": True,
    "icl_exclude_db": False,
    "sql_include_question": True,
    "execution_timeout": 30,
    "workers": 4,
    "max_prompt_chars": 45000,
    "retriever": "tfidf",
    "embedding_model": "",
    "embedding_model_en": "",
    "embedding_model_zh": "",
    "embedding_device": "cpu",
    "embedding_batch_size": 32,
    "embedding_max_length": 512,
    "embedding_cache_dir": "cache/embeddings",
    "max_tokens_guidelines": 1800,
    "meta_max_items_per_cluster": 12,
}


def _resolve_path(value: str) -> str:
    if os.path.isabs(value):
        return value
    return os.path.join(PROJECT_ROOT, value)


def load_config(path: Optional[str] = None, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = dict(DEFAULTS)
    if path:
        with open(path, "r", encoding="utf-8") as fh:
            cfg.update(json.load(fh))
    if overrides:
        cfg.update({k: v for k, v in overrides.items() if v is not None})
    cfg["data_dir"] = os.path.abspath(os.path.expanduser(cfg["data_dir"]))
    cfg["prompt_dir"] = _resolve_path(os.path.expanduser(cfg["prompt_dir"]))
    cfg["embedding_cache_dir"] = _resolve_path(os.path.expanduser(cfg["embedding_cache_dir"]))
    for key in ("embedding_model", "embedding_model_en", "embedding_model_zh"):
        if cfg.get(key):
            cfg[key] = os.path.abspath(os.path.expanduser(cfg[key]))
    return cfg


def prompt_path(cfg: Dict[str, Any], key: str) -> str:
    value = cfg[key]
    if os.path.isabs(value):
        return value
    return os.path.join(cfg["prompt_dir"], value)


def read_prompt(cfg: Dict[str, Any], key: str) -> str:
    path = prompt_path(cfg, key)
    if not os.path.exists(path):
        return ""
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read().strip()
