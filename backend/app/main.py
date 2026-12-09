"""ASGI entrypoint for `uvicorn backend.app.main:app`."""

from __future__ import annotations

from backend.app.factory import create_app

app = create_app()
