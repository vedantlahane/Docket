"""Text embedding providers for FAISS policy indexing and semantic retrieval."""

from __future__ import annotations

import hashlib
import re
import threading
from typing import Any, Protocol, cast

import numpy as np

_TOKEN_RE = re.compile(r"[a-z0-9]+")
_HASH_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "are",
        "with",
        "that",
        "this",
        "from",
        "under",
        "any",
        "per",
        "must",
        "all",
        "via",
        "category",
        "vendor",
        "bill",
        "claim",
        "expense",
    }
)
_CONCEPT_MAP: dict[str, str] = {
    "lodging": "sem:lodging",
    "hotel": "sem:lodging",
    "inn": "sem:lodging",
    "stay": "sem:lodging",
    "residency": "sem:lodging",
    "accommodation": "sem:lodging",
    "night": "sem:lodging",
    "meals": "sem:meals",
    "meal": "sem:meals",
    "dinner": "sem:meals",
    "lunch": "sem:meals",
    "breakfast": "sem:meals",
    "bistro": "sem:meals",
    "cafe": "sem:meals",
    "restaurant": "sem:meals",
    "steakhouse": "sem:meals",
    "grill": "sem:meals",
    "airfare": "sem:travel",
    "flight": "sem:travel",
    "airline": "sem:travel",
    "travel": "sem:travel",
    "ticket": "sem:travel",
    "taxi": "sem:transport",
    "cab": "sem:transport",
    "uber": "sem:transport",
    "transport": "sem:transport",
    "airport": "sem:transport",
    "rail": "sem:transport",
}
_FASTEMBED_LOCK = threading.Lock()
_FASTEMBED_MODELS: dict[str, Any] = {}


def clear_fastembed_cache() -> None:
    """Clear process-local fastembed model cache (used primarily by tests)."""
    with _FASTEMBED_LOCK:
        _FASTEMBED_MODELS.clear()


class EmbeddingProvider(Protocol):
    """Contract for converting text chunks and queries into L2-normalized vectors."""

    dimension: int
    model_name: str

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Return float32 matrix of shape (len(texts), dimension), L2-normalized."""


class LocalHashEmbeddingProvider:
    """Deterministic feature-hashing embedder over word unigrams, bigrams, and char trigrams.

    Provides zero-dependency local semantic-lexical similarity for FAISS without
    requiring external API keys or heavy model downloads.
    """

    def __init__(self, dimension: int = 384, model_name: str = "local-hash-384") -> None:
        if dimension <= 0:
            raise ValueError("Embedding dimension must be positive.")
        self.dimension = dimension
        self.model_name = model_name

    def _hash_feature(self, feature: str, weight: float, vec: np.ndarray) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        raw_val = int.from_bytes(digest, "little")
        bucket = raw_val % self.dimension
        sign = 1.0 if ((raw_val >> 63) & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    def _embed_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dimension, dtype=np.float32)
        tokens = [t for t in _TOKEN_RE.findall(text.lower()) if t not in _HASH_STOPWORDS and len(t) >= 2]
        if not tokens:
            return vec

        for i, tok in enumerate(tokens):
            self._hash_feature(f"w:{tok}", 2.0, vec)
            if len(tok) >= 4:
                self._hash_feature(f"st:{tok[:4]}", 1.8, vec)
            concept = _CONCEPT_MAP.get(tok)
            if concept is not None:
                self._hash_feature(concept, 1.5, vec)
            if i + 1 < len(tokens):
                self._hash_feature(f"bg:{tok}_{tokens[i + 1]}", 1.0, vec)
            if len(tok) >= 3:
                for pos in range(len(tok) - 2):
                    self._hash_feature(f"c3:{tok[pos : pos + 3]}", 0.15, vec)

        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec /= norm
        return vec

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        matrix = np.vstack([self._embed_one(text) for text in texts]).astype(np.float32)
        return matrix


class FastEmbedEmbeddingProvider:
    """CPU-only ONNX embedding provider via fastembed, cached once per process."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-small-en-v1.5",
        dimension: int = 384,
        cache_dir: str | None = None,
    ) -> None:
        if dimension <= 0:
            raise ValueError("Embedding dimension must be positive.")
        self.model_name = model_name
        self.dimension = dimension
        self.cache_dir = cache_dir

    def _get_model(self) -> Any:
        cache_key = f"{self.model_name}::{self.cache_dir or ''}"
        with _FASTEMBED_LOCK:
            model = _FASTEMBED_MODELS.get(cache_key)
            if model is None:
                from fastembed import TextEmbedding

                kwargs: dict[str, Any] = {
                    "model_name": self.model_name,
                    "providers": ["CPUExecutionProvider"],
                }
                if self.cache_dir:
                    kwargs["cache_dir"] = self.cache_dir
                model = TextEmbedding(**kwargs)
                _FASTEMBED_MODELS[cache_key] = model
            return model

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        model = self._get_model()
        raw_vecs = list(model.embed(texts, batch_size=64))
        matrix = np.vstack([np.asarray(vec, dtype=np.float32) for vec in raw_vecs]).astype(np.float32)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms[norms == 0.0] = 1.0
        normalized = (matrix / norms).astype(np.float32)
        if normalized.ndim == 2 and normalized.shape[1] > 0:
            self.dimension = int(normalized.shape[1])
        return cast(np.ndarray, normalized)
