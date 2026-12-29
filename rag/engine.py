"""Hybrid BM25 + vector RAG engine with FAISS when available, otherwise numpy."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import numpy as np

TOKEN_RE = re.compile(r"[a-z0-9_]+", re.IGNORECASE)


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in TOKEN_RE.findall(text)]


def hashed_embed(text: str, dim: int) -> np.ndarray:
    vector = np.zeros(dim, dtype=np.float32)
    tokens = tokenize(text)
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.md5(token.encode("utf-8")).hexdigest()
        value = int(digest, 16)
        vector[value % dim] += 1.0
        vector[(value // dim) % dim] -= 0.35
    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector /= norm
    return vector


class BM25Index:
    def __init__(self, corpus_tokens: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        self.corpus_tokens = corpus_tokens
        self.k1 = k1
        self.b = b
        self.doc_count = len(corpus_tokens)
        self.avgdl = (
            sum(len(doc) for doc in corpus_tokens) / self.doc_count if self.doc_count else 0.0
        )
        self.doc_freq: dict[str, int] = {}
        for doc in corpus_tokens:
            for token in set(doc):
                self.doc_freq[token] = self.doc_freq.get(token, 0) + 1

    def scores(self, query: str) -> np.ndarray:
        query_tokens = tokenize(query)
        scores = np.zeros(self.doc_count, dtype=np.float32)
        if not query_tokens or self.doc_count == 0:
            return scores
        for index, doc in enumerate(self.corpus_tokens):
            score = 0.0
            doc_len = len(doc) or 1
            tf_map: dict[str, int] = {}
            for token in doc:
                tf_map[token] = tf_map.get(token, 0) + 1
            for token in query_tokens:
                if token not in tf_map:
                    continue
                df = self.doc_freq.get(token, 0)
                idf = math.log(1.0 + (self.doc_count - df + 0.5) / (df + 0.5))
                tf = tf_map[token]
                denom = tf + self.k1 * (1.0 - self.b + self.b * doc_len / max(self.avgdl, 1e-6))
                score += idf * (tf * (self.k1 + 1.0) / denom)
            scores[index] = score
        return scores


def _minmax(values: np.ndarray) -> np.ndarray:
    if values.size == 0:
        return values
    lo = float(values.min())
    hi = float(values.max())
    if hi - lo < 1e-9:
        return np.zeros_like(values)
    return (values - lo) / (hi - lo)


@dataclass
class RagDocument:
    doc_id: str
    category: str
    title: str
    text: str
    metadata: dict[str, Any]


class HybridRagEngine:
    def __init__(self, embedding_dim: int = 256) -> None:
        self.embedding_dim = embedding_dim
        self.documents: list[RagDocument] = []
        self.bm25: BM25Index | None = None
        self.vectors: np.ndarray | None = None
        self._faiss_index: Any = None

    def build(self, documents: Iterable[RagDocument]) -> None:
        self.documents = list(documents)
        tokens = [tokenize(f"{doc.title} {doc.text} {doc.category}") for doc in self.documents]
        self.bm25 = BM25Index(tokens)
        self.vectors = np.vstack(
            [hashed_embed(f"{doc.title}\n{doc.text}", self.embedding_dim) for doc in self.documents]
        ) if self.documents else np.zeros((0, self.embedding_dim), dtype=np.float32)
        self._faiss_index = None
        try:
            import faiss  # type: ignore

            if len(self.documents) > 0:
                index = faiss.IndexFlatIP(self.embedding_dim)
                index.add(self.vectors)
                self._faiss_index = index
        except Exception:
            self._faiss_index = None

    def save(self, directory: Path) -> None:
        directory.mkdir(parents=True, exist_ok=True)
        payload = [
            {
                "doc_id": doc.doc_id,
                "category": doc.category,
                "title": doc.title,
                "text": doc.text,
                "metadata": doc.metadata,
            }
            for doc in self.documents
        ]
        (directory / "documents.json").write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        if self.vectors is not None:
            np.save(directory / "vectors.npy", self.vectors)
        meta = {
            "embedding_dim": self.embedding_dim,
            "count": len(self.documents),
            "backend": "faiss" if self._faiss_index is not None else "numpy",
        }
        (directory / "meta.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        if self._faiss_index is not None:
            try:
                import faiss  # type: ignore

                faiss.write_index(self._faiss_index, str(directory / "index.faiss"))
            except Exception:
                pass

    def load(self, directory: Path) -> None:
        payload = json.loads((directory / "documents.json").read_text(encoding="utf-8"))
        documents = [
            RagDocument(
                doc_id=item["doc_id"],
                category=item["category"],
                title=item["title"],
                text=item["text"],
                metadata=item.get("metadata", {}),
            )
            for item in payload
        ]
        self.build(documents)
        vectors_path = directory / "vectors.npy"
        if vectors_path.is_file():
            self.vectors = np.load(vectors_path)

    def search(
        self,
        query: str,
        category: str | None = None,
        top_k: int = 6,
    ) -> list[dict[str, Any]]:
        if not self.documents or self.bm25 is None or self.vectors is None:
            return []
        bm25_scores = _minmax(self.bm25.scores(query))
        query_vec = hashed_embed(query, self.embedding_dim)
        if self._faiss_index is not None:
            vector_scores = np.zeros(len(self.documents), dtype=np.float32)
            k = min(len(self.documents), max(top_k * 4, top_k))
            sims, indices = self._faiss_index.search(query_vec.reshape(1, -1), k)
            for score, idx in zip(sims[0], indices[0]):
                if idx >= 0:
                    vector_scores[int(idx)] = float(score)
            vector_scores = _minmax(vector_scores)
        else:
            vector_scores = _minmax(self.vectors @ query_vec)

        hybrid = 0.55 * bm25_scores + 0.45 * vector_scores
        ranked = sorted(range(len(self.documents)), key=lambda i: float(hybrid[i]), reverse=True)
        results: list[dict[str, Any]] = []
        for index in ranked:
            doc = self.documents[index]
            if category and doc.category != category and doc.metadata.get("asset_category") != category:
                continue
            results.append(
                {
                    "doc_id": doc.doc_id,
                    "category": doc.category,
                    "title": doc.title,
                    "score": round(float(hybrid[index]), 4),
                    "text": doc.text[:1200],
                    "metadata": doc.metadata,
                }
            )
            if len(results) >= top_k:
                break
        return results
