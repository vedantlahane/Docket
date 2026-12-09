"""Unit tests for storage, queue, embedding, and FAISS vector store adapters."""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from backend.app.adapters.embeddings import LocalHashEmbeddingProvider
from backend.app.adapters.queue import InMemoryQueueBackend
from backend.app.adapters.storage import LocalObjectStorage
from backend.app.adapters.vector_store import FaissPolicyVectorStore
from backend.app.core.exceptions import DomainValidationError, NotFoundError


def test_local_object_storage_lifecycle_and_traversal_guard(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path / "bucket")
    key = storage.put_object("claims/1/invoice.pdf", b"pdf-bytes")
    assert storage.get_object(key) == b"pdf-bytes"

    with pytest.raises(DomainValidationError):
        storage.put_object("../outside.txt", b"bad")

    storage.delete_object(key)
    with pytest.raises(NotFoundError):
        storage.get_object(key)


def test_in_memory_queue_dlq_and_cache_ttl() -> None:
    queue = InMemoryQueueBackend()
    job_id = queue.enqueue("claims", {"claim_id": "c-1"})
    assert queue.queue_depth("claims") == 1

    popped = queue.dequeue("claims")
    assert popped is not None and popped["job_id"] == job_id
    assert queue.queue_depth("claims") == 0

    queue.send_to_dlq("dlq", popped, "transient retries exhausted")
    assert queue.queue_depth("dlq") == 1

    queue.cache_set("k1", "v1", ttl_seconds=1)
    assert queue.cache_get("k1") == "v1"
    time.sleep(1.05)
    assert queue.cache_get("k1") is None


def test_faiss_allowed_ids_filtering_and_dimension_guard(tmp_path: Path) -> None:
    index_path = tmp_path / "faiss" / "policies.index"
    embedder = LocalHashEmbeddingProvider(dimension=64)
    store = FaissPolicyVectorStore(index_path=index_path, dimension=64)

    vectors = embedder.embed_texts(
        [
            "hotel lodging expense cap 250 dollars",
            "hotel lodging expense cap 250 dollars duplicate high score",
            "international airfare economy booking requirement",
        ]
    )
    store.add_vectors([101, 102, 103], vectors)

    # Even though 101 and 102 match the lodging query strongly, filtering to [103] returns only 103
    query = embedder.embed_texts(["hotel lodging expense cap"])
    filtered = store.search(query, top_k=5, allowed_ids=[103])
    assert [hit.faiss_index_id for hit in filtered] == [103]

    # Reloading with wrong dimension raises ValueError
    with pytest.raises(ValueError):
        FaissPolicyVectorStore(index_path=index_path, dimension=128)
