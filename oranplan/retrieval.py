"""Lexical/embedding retrieval for schema elements and in-context examples.

The paper uses an embedding-based retriever. This reproduction ships a
dependency-light TF-IDF retriever (word + character n-grams) that works for both
English and Chinese and needs no model download. The interface is intentionally
small so an embedding retriever can be dropped in later.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Dict, List, Optional, Sequence

try:  # pragma: no cover - exercised implicitly
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.pipeline import FeatureUnion

    _HAS_SKLEARN = True
except Exception:  # noqa: BLE001
    _HAS_SKLEARN = False


_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]")


def _tokens(text: str) -> List[str]:
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


def _overlap_scores(query: str, docs: Sequence[str]) -> List[float]:
    q = Counter(_tokens(query))
    qn = math.sqrt(sum(v * v for v in q.values())) or 1.0
    scores = []
    for doc in docs:
        d = Counter(_tokens(doc))
        dot = sum(q[t] * d[t] for t in q)
        dn = math.sqrt(sum(v * v for v in d.values())) or 1.0
        scores.append(dot / (qn * dn))
    return scores


class _TfidfIndex:
    def __init__(self, docs: Sequence[str]):
        self.docs = list(docs)
        self._vectorizer = None
        self._matrix = None
        if _HAS_SKLEARN and self.docs:
            try:
                self._vectorizer = FeatureUnion(
                    [
                        (
                            "word",
                            TfidfVectorizer(
                                analyzer="word",
                                ngram_range=(1, 2),
                                sublinear_tf=True,
                                token_pattern=r"[A-Za-z0-9_]+|[\u4e00-\u9fff]",
                            ),
                        ),
                        (
                            "char",
                            TfidfVectorizer(
                                analyzer="char_wb",
                                ngram_range=(2, 4),
                                sublinear_tf=True,
                            ),
                        ),
                    ]
                )
                self._matrix = self._vectorizer.fit_transform(self.docs)
            except ValueError:
                self._vectorizer = None
                self._matrix = None

    def scores(self, query: str) -> List[float]:
        if self._vectorizer is not None and self._matrix is not None:
            q = self._vectorizer.transform([query])
            return [float(x) for x in (self._matrix @ q.T).toarray().ravel()]
        return _overlap_scores(query, self.docs)

    def top_k(self, query: str, k: int) -> List[int]:
        scores = self.scores(query)
        order = sorted(range(len(self.docs)), key=lambda i: scores[i], reverse=True)
        return order[:k]


class _EmbeddingIndex:
    def __init__(self, docs: Sequence[str], embedder, namespace: str):
        self.docs = list(docs)
        self.embedder = embedder
        self.namespace = namespace
        if self.docs:
            self.matrix = embedder.encode(self.docs, namespace=namespace)
        else:
            self.matrix = None

    def scores(self, query: str) -> List[float]:
        if self.matrix is None:
            return []
        query_vec = self.embedder.encode([query])[0]
        return [float(x) for x in (self.matrix @ query_vec)]

    def top_k(self, query: str, k: int) -> List[int]:
        scores = self.scores(query)
        order = sorted(range(len(self.docs)), key=lambda i: scores[i], reverse=True)
        return order[:k]


def _make_index(docs, embedder=None, namespace: Optional[str] = None):
    if embedder is not None:
        return _EmbeddingIndex(docs, embedder, namespace or "docs")
    return _TfidfIndex(docs)


class SchemaRetriever:
    def __init__(self, schema, embedder=None, namespace: Optional[str] = None):
        self.schema = schema
        self.docs = [schema.table_doc(t) for t in schema.tables]
        self.index = _make_index(
            self.docs, embedder, namespace or f"schema-{schema.db_id}"
        )

    def retrieve(self, query: str, k: int) -> List[str]:
        if not self.schema.tables:
            return []
        k = min(k, len(self.schema.tables))
        if k >= len(self.schema.tables):
            return self.schema.table_names
        idx = self.index.top_k(query, k)
        # keep the original schema order for deterministic prompts
        ordered = [self.schema.table_names[i] for i in sorted(idx)]
        return ordered


class ICLRetriever:
    def __init__(
        self,
        examples: Sequence[Dict[str, Any]],
        embedder=None,
        namespace: Optional[str] = None,
    ):
        self.examples = [e for e in examples if e.get("question") and e.get("query")]
        self.index = _make_index(
            [e["question"] for e in self.examples],
            embedder,
            namespace or "icl",
        )

    def retrieve(
        self,
        query: str,
        k: int,
        prefer_db: Optional[str] = None,
        exclude_db: Optional[str] = None,
        exclude_id: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        if not self.examples:
            return []
        scores = self.index.scores(query)
        order = sorted(range(len(self.examples)), key=lambda i: scores[i], reverse=True)
        if exclude_db is not None:
            order = [i for i in order if self.examples[i].get("db_id") != exclude_db]
        if exclude_id is not None:
            order = [i for i in order if self.examples[i].get("id") != exclude_id]
        if prefer_db and prefer_db != exclude_db:
            same = [i for i in order if self.examples[i].get("db_id") == prefer_db]
            other = [i for i in order if self.examples[i].get("db_id") != prefer_db]
            order = same + other
        return [self.examples[i] for i in order[:k]]
