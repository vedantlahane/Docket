"""LangGraph durable checkpointer builder (PostgresSaver in prod/CI, MemorySaver on SQLite)."""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def _normalize_psycopg_conninfo(database_url: str) -> str:
    if database_url.startswith("postgresql+psycopg://"):
        return "postgresql://" + database_url.removeprefix("postgresql+psycopg://")
    return database_url


def build_checkpointer(database_url: str) -> tuple[BaseCheckpointSaver[Any], ConnectionPool[Any] | None]:
    """Return a durable PostgresSaver on PostgreSQL or MemorySaver on SQLite."""
    normalized = database_url.strip()
    if normalized.lower().startswith("postgresql"):
        conninfo = _normalize_psycopg_conninfo(normalized)
        pool: ConnectionPool[Any] = ConnectionPool(
            conninfo=conninfo,
            min_size=1,
            max_size=5,
            kwargs={"autocommit": True, "prepare_threshold": 0, "row_factory": dict_row},
            open=True,
        )
        saver = PostgresSaver(pool)
        saver.setup()
        return saver, pool
    return MemorySaver(), None
