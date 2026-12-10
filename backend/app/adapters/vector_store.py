"""FAISS vector store for versioned policy chunk embeddings."""

from __future__ import annotations

import hashlib
import os
import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import faiss
import numpy as np


def chunk_uuid_to_faiss_id(chunk_id: uuid.UUID) -> int:
    """Derive a stable non-negative 63-bit integer ID suitable for FAISS and SQL BIGINT."""
    digest = hashlib.blake2b(chunk_id.bytes, digest_size=8).digest()
    return int.from_bytes(digest, "big") & 0x7FFF_FFFF_FFFF_FFFF


@dataclass(frozen=True)
class FaissVectorHit:
    """Single vector similarity match returned by FAISS."""

    faiss_index_id: int
    score: float


class FaissPolicyVectorStore:
    """Persistent FAISS IndexIDMap2(IndexFlatIP) store for policy chunk embeddings."""

    def __init__(self, index_path: Path, dimension: int) -> None:
        if dimension <= 0:
            raise ValueError("FAISS index dimension must be positive.")
        self.index_path = Path(index_path)
        self.dimension = dimension
        self._lock = threading.RLock()
        self._index = self._load_or_create_index()

    def _create_empty_index(self) -> faiss.IndexIDMap2:
        base_index = faiss.IndexFlatIP(self.dimension)
        return faiss.IndexIDMap2(base_index)

    def _load_or_create_index(self) -> faiss.IndexIDMap2:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        if self.index_path.is_file():
            loaded = faiss.read_index(str(self.index_path))
            if loaded.d != self.dimension:
                raise ValueError(
                    f"Existing FAISS index dimension ({loaded.d}) does not match "
                    f"configured dimension ({self.dimension})."
                )
            return cast(faiss.IndexIDMap2, loaded)
        return self._create_empty_index()

    def _persist(self) -> None:
        self.index_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.index_path.with_suffix(self.index_path.suffix + ".tmp")
        faiss.write_index(self._index, str(tmp_path))
        os.replace(tmp_path, self.index_path)

    @staticmethod
    def _normalize_matrix(vectors: np.ndarray) -> np.ndarray:
        arr = np.asarray(vectors, dtype=np.float32)
        if arr.ndim == 1:
            arr = arr.reshape(1, -1)
        if arr.size == 0:
            return arr
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms = np.where(norms > 0.0, norms, 1.0)
        return (arr / norms).astype(np.float32)

    def add_vectors(self, ids: list[int], vectors: np.ndarray) -> None:
        """Add or replace vectors in the FAISS index and persist atomically."""
        if not ids:
            return
        norm_vecs = self._normalize_matrix(vectors)
        if norm_vecs.shape[0] != len(ids) or norm_vecs.shape[1] != self.dimension:
            raise ValueError(f"Expected vector shape ({len(ids)}, {self.dimension}), got {norm_vecs.shape}.")
        id_array = np.asarray(ids, dtype=np.int64)
        with self._lock:
            # Remove existing IDs if present so re-indexing chunks stays idempotent
            if self._index.ntotal > 0:
                selector = faiss.IDSelectorBatch(id_array)
                self._index.remove_ids(selector)
            self._index.add_with_ids(norm_vecs, id_array)
            self._persist()

    def remove_ids(self, ids: list[int]) -> int:
        """Delete vectors by ID from the FAISS index and persist."""
        if not ids:
            return 0
        id_array = np.asarray(ids, dtype=np.int64)
        with self._lock:
            if self._index.ntotal == 0:
                return 0
            selector = faiss.IDSelectorBatch(id_array)
            removed = int(self._index.remove_ids(selector))
            if removed > 0:
                self._persist()
            return removed

    def search(
        self,
        query_vector: np.ndarray,
        top_k: int = 5,
        allowed_ids: list[int] | None = None,
    ) -> list[FaissVectorHit]:
        """Return top_k nearest vectors by cosine similarity, optionally restricted to allowed_ids."""
        if top_k <= 0 or (allowed_ids is not None and not allowed_ids):
            return []
        norm_query = self._normalize_matrix(query_vector)
        if norm_query.shape != (1, self.dimension):
            raise ValueError(f"Expected query shape (1, {self.dimension}), got {norm_query.shape}.")
        with self._lock:
            if self._index.ntotal == 0:
                return []
            if allowed_ids is not None:
                k = min(top_k, int(self._index.ntotal), len(allowed_ids))
                selector = faiss.IDSelectorBatch(np.asarray(allowed_ids, dtype=np.int64))
                params = faiss.SearchParameters(sel=selector)  # type: ignore[call-arg]
                scores, ids = self._index.search(norm_query, k, params=params)
            else:
                k = min(top_k, int(self._index.ntotal))
                scores, ids = self._index.search(norm_query, k)

        hits: list[FaissVectorHit] = []
        for idx_val, score_val in zip(ids[0], scores[0], strict=True):
            if int(idx_val) < 0:
                continue
            hits.append(FaissVectorHit(faiss_index_id=int(idx_val), score=float(score_val)))
        return hits

    def count(self) -> int:
        """Return total indexed vector count."""
        with self._lock:
            return int(self._index.ntotal)

    def healthcheck(self) -> bool:
        """Verify the FAISS index is initialized and writable directory exists."""
        with self._lock:
            return self._index is not None and self.index_path.parent.exists()
