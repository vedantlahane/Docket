"""Text embedding providers for FAISS policy indexing and semantic retrieval."""

from __future__ import annotations

import hashlib
import re
from typing import Protocol

import numpy as np

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class EmbeddingProvider(Protocol):
    """Contract for converting text chunks and queries into L2-normalized vectors."""

    dimension: int

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        """Return float32 matrix of shape (len(texts), dimension), L2-normalized."""


class LocalHashEmbeddingProvider:
    """Deterministic feature-hashing embedder over word unigrams, bigrams, and char trigrams.

    Provides zero-dependency local semantic-lexical similarity for FAISS without
    requiring external API keys or heavy model downloads.
    """

    def __init__(self, dimension: int = 384) -> None:
        if dimension <= 0:
            raise ValueError("Embedding dimension must be positive.")
        self.dimension = dimension

    def _hash_feature(self, feature: str, weight: float, vec: np.ndarray) -> None:
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        raw_val = int.from_bytes(digest, "little")
        bucket = raw_val % self.dimension
        sign = 1.0 if ((raw_val >> 63) & 1) == 0 else -1.0
        vec[bucket] += sign * weight

    def _embed_one(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dimension, dtype=np.float32)
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec

        for i, tok in enumerate(tokens):
            self._hash_feature(f"w:{tok}", 1.5, vec)
            if i + 1 < len(tokens):
                self._hash_feature(f"bg:{tok}_{tokens[i + 1]}", 1.2, vec)
            if len(tok) >= 3:
                for pos in range(len(tok) - 2):
                    self._hash_feature(f"c3:{tok[pos : pos + 3]}", 0.4, vec)

        norm = float(np.linalg.norm(vec))
        if norm > 0.0:
            vec /= norm
        return vec

    def embed_texts(self, texts: list[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, self.dimension), dtype=np.float32)
        matrix = np.vstack([self._embed_one(text) for text in texts]).astype(np.float32)
        return matrix
