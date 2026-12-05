"""Local sentence-embedding backend for schema and ICL retrieval.

Uses HuggingFace ``transformers`` (no sentence-transformers dependency) and
respects the model's ``1_Pooling/config.json`` (CLS or mean pooling). Vectors
are L2-normalized, so cosine similarity is a dot product.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from typing import Dict, List, Optional, Sequence

import numpy as np


def _pick_device(torch, min_free_bytes: int = 4 * 1024**3) -> str:
    """Pick the CUDA device with the most free memory, else CPU."""
    if not torch.cuda.is_available():
        return "cpu"
    best = None
    best_free = 0
    for index in range(torch.cuda.device_count()):
        try:
            free, _total = torch.cuda.mem_get_info(index)
        except Exception:  # noqa: BLE001
            continue
        if free > best_free:
            best_free = free
            best = index
    if best is not None and best_free >= min_free_bytes:
        return f"cuda:{best}"
    return "cpu"


class LocalEmbedder:
    def __init__(
        self,
        model_path: str,
        device: str = "cpu",
        batch_size: int = 32,
        max_length: int = 512,
        cache_dir: Optional[str] = None,
    ):
        import torch
        from transformers import AutoModel, AutoTokenizer

        self._torch = torch
        self.model_path = model_path
        self.batch_size = max(1, int(batch_size))
        self.max_length = max(16, int(max_length))
        self.cache_dir = cache_dir

        pool_cfg = {}
        pool_path = os.path.join(model_path, "1_Pooling", "config.json")
        if os.path.exists(pool_path):
            with open(pool_path, "r", encoding="utf-8") as fh:
                pool_cfg = json.load(fh)
        self.cls_pool = bool(pool_cfg.get("pooling_mode_cls_token")) and not bool(
            pool_cfg.get("pooling_mode_mean_tokens")
        )

        if device == "auto":
            device = _pick_device(torch)
        if device.startswith("cuda") and not torch.cuda.is_available():
            device = "cpu"
        self.device = device
        self.tokenizer = AutoTokenizer.from_pretrained(model_path)
        self.model = AutoModel.from_pretrained(model_path).to(device).eval()

        self._mem: Dict[str, np.ndarray] = {}
        self._disk: Dict[str, Dict[str, np.ndarray]] = {}
        self._lock = threading.Lock()

    @property
    def slug(self) -> str:
        return os.path.basename(self.model_path.rstrip("/")) or "embedder"

    @property
    def dim(self) -> int:
        return int(self.model.config.hidden_size)

    def _key(self, text: str) -> str:
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _ns_path(self, namespace: str) -> str:
        return os.path.join(self.cache_dir, self.slug, namespace + ".npz")

    def _load_namespace(self, namespace: str) -> Dict[str, np.ndarray]:
        if namespace in self._disk:
            return self._disk[namespace]
        table: Dict[str, np.ndarray] = {}
        if self.cache_dir:
            path = self._ns_path(namespace)
            if os.path.exists(path):
                try:
                    data = np.load(path, allow_pickle=False)
                    for h, v in zip(data["hashes"], data["vectors"]):
                        table[str(h)] = v.astype(np.float32)
                except Exception:  # noqa: BLE001 - corrupt cache is ignored
                    table = {}
        self._disk[namespace] = table
        return table

    def _save_namespace(self, namespace: str) -> None:
        if not self.cache_dir:
            return
        table = self._disk.get(namespace) or {}
        if not table:
            return
        path = self._ns_path(namespace)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.savez(
            path,
            hashes=np.array(list(table.keys())),
            vectors=np.stack(list(table.values())).astype(np.float32),
        )

    def _forward_on(self, device: str, texts: Sequence[str]) -> np.ndarray:
        import torch

        vectors: List[np.ndarray] = []
        with torch.no_grad():
            for start in range(0, len(texts), self.batch_size):
                batch = list(texts[start : start + self.batch_size])
                enc = self.tokenizer(
                    batch,
                    padding=True,
                    truncation=True,
                    max_length=self.max_length,
                    return_tensors="pt",
                )
                enc = {k: v.to(device) for k, v in enc.items()}
                output = self.model(**enc)
                last = output.last_hidden_state
                if self.cls_pool:
                    emb = last[:, 0]
                else:
                    mask = enc["attention_mask"].unsqueeze(-1).float()
                    emb = (last * mask).sum(dim=1) / mask.sum(dim=1).clamp(min=1e-9)
                emb = torch.nn.functional.normalize(emb, p=2, dim=1)
                vectors.append(emb.detach().cpu().numpy().astype(np.float32))
        if not vectors:
            return np.zeros((0, self.dim), dtype=np.float32)
        return np.concatenate(vectors, axis=0)

    def _forward(self, texts: Sequence[str]) -> np.ndarray:
        try:
            return self._forward_on(self.device, texts)
        except Exception as exc:  # noqa: BLE001 - CUDA OOM fallback
            if self.device != "cpu" and "out of memory" in str(exc).lower():
                self.model.to("cpu")
                self.device = "cpu"
                return self._forward_on("cpu", texts)
            raise

    def encode(self, texts: Sequence[str], namespace: Optional[str] = None) -> np.ndarray:
        texts = list(texts)
        if not texts:
            return np.zeros((0, self.dim), dtype=np.float32)
        result: List[Optional[np.ndarray]] = [None] * len(texts)
        hashes = [self._key(t) for t in texts]
        with self._lock:
            table = self._load_namespace(namespace) if namespace else {}
            missing_texts: List[str] = []
            missing_idx: List[int] = []
            for i, (h, text) in enumerate(zip(hashes, texts)):
                vec = self._mem.get(h)
                if vec is None and namespace:
                    vec = table.get(h)
                if vec is None:
                    missing_texts.append(text)
                    missing_idx.append(i)
                else:
                    result[i] = vec
            if missing_texts:
                new_vectors = self._forward(missing_texts)
                for idx, vec in zip(missing_idx, new_vectors):
                    result[idx] = vec
                    self._mem[hashes[idx]] = vec
                    if namespace:
                        table[hashes[idx]] = vec
                if namespace:
                    self._save_namespace(namespace)
        return np.stack([v for v in result if v is not None]).astype(np.float32)
