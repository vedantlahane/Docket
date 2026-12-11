"""Executable offline 20-claim and 50-claim concurrent load benchmark measuring p50/p95 and RSS."""

from __future__ import annotations

import json
import statistics
import sys
import tempfile
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from backend.app.core.config import Settings  # noqa: E402
from backend.app.factory import create_app  # noqa: E402
from backend.app.schemas.auth import UserRegisterIn  # noqa: E402
from backend.app.schemas.common import UserRole  # noqa: E402
from backend.app.services.auth_service import AuthService  # noqa: E402


def _pct(sorted_vals: list[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((p / 100.0) * (len(sorted_vals) - 1)))))
    return round(sorted_vals[idx], 2)


def run_concurrent_benchmark(*, concurrency: int = 50, process_batch: int = 20) -> dict[str, Any]:
    """Benchmark concurrent claim uploads, API read p95 latency, worker batch drain, and memory delta."""
    tracemalloc.start()
    mem_before, _ = tracemalloc.get_traced_memory()

    with tempfile.TemporaryDirectory() as tmpdir:
        root = Path(tmpdir)
        cfg = Settings(
            app_env="test",
            database_url=f"sqlite:///{(root / 'load.db').as_posix()}?check_same_thread=False",
            local_storage_dir=root / "s3",
            faiss_index_path=root / "faiss" / "policies.index",
            llm_provider="fallback",
            embedding_backend="local_hash",
            ocr_backend="text_only",
        )
        app = create_app(cfg)
        try:
            with app.state.session_factory() as db:
                AuthService.create_user(
                    db,
                    payload=UserRegisterIn(
                        email="load-emp@docket.local",
                        full_name="Load Employee",
                        password="LoadTestPass123!",
                        role=UserRole.EMPLOYEE,
                    ),
                )
                AuthService.create_user(
                    db,
                    payload=UserRegisterIn(
                        email="load-rev@docket.local",
                        full_name="Load Reviewer",
                        password="LoadTestPass123!",
                        role=UserRole.REVIEWER,
                    ),
                    allow_privileged_roles=True,
                )

            with TestClient(app) as client:
                emp_tok = client.post(
                    "/api/v1/auth/login",
                    json={"email": "load-emp@docket.local", "password": "LoadTestPass123!"},
                ).json()["access_token"]
                rev_tok = client.post(
                    "/api/v1/auth/login",
                    json={"email": "load-rev@docket.local", "password": "LoadTestPass123!"},
                ).json()["access_token"]
                emp_h = {"Authorization": f"Bearer {emp_tok}"}
                rev_h = {"Authorization": f"Bearer {rev_tok}"}

                submit_lat_ms: list[float] = []
                read_lat_ms: list[float] = []
                errors = 0
                lock = threading.Lock()

                def _one_submit(idx: int) -> None:
                    nonlocal errors
                    t0 = time.perf_counter()
                    r = client.post(
                        "/api/v1/claims",
                        headers={**emp_h, "Idempotency-Key": f"bench-sub-{idx}"},
                        json={
                            "vendor_name": f"Benchmark Vendor {idx}",
                            "invoice_number": f"BM-{idx:04d}",
                            "invoice_date": "2026-12-01",
                            "currency": "USD",
                            "subtotal": "40.00",
                            "tax_amount": "4.00",
                            "total_amount": "44.00",
                            "category": "meals",
                            "enqueue_processing": True,
                        },
                    )
                    ms = (time.perf_counter() - t0) * 1000
                    with lock:
                        submit_lat_ms.append(ms)
                        if r.status_code not in (200, 201):
                            errors += 1

                def _one_read(idx: int) -> None:
                    nonlocal errors
                    path = "/api/v1/claims?limit=20" if idx % 2 == 0 else "/api/v1/reviews/queue?limit=20"
                    t0 = time.perf_counter()
                    r = client.get(path, headers=rev_h)
                    ms = (time.perf_counter() - t0) * 1000
                    with lock:
                        read_lat_ms.append(ms)
                        if r.status_code != 200:
                            errors += 1

                with ThreadPoolExecutor(max_workers=10) as pool:
                    list(pool.map(_one_submit, range(concurrency)))
                    list(pool.map(_one_read, range(concurrency)))

                steady_read_ms: list[float] = []
                for idx in range(concurrency):
                    path = "/api/v1/claims?limit=20" if idx % 2 == 0 else "/api/v1/reviews/queue?limit=20"
                    t0 = time.perf_counter()
                    r = client.get(path, headers=rev_h)
                    steady_read_ms.append((time.perf_counter() - t0) * 1000)
                    if r.status_code != 200:
                        errors += 1

                t_drain = time.perf_counter()
                drain_res = client.post(f"/api/v1/worker/drain?max_jobs={process_batch}", headers=rev_h)
                drain_sec = round(time.perf_counter() - t_drain, 3)

                mem_cur, mem_peak = tracemalloc.get_traced_memory()
                tracemalloc.stop()

                submit_sorted = sorted(submit_lat_ms)
                steady_sorted = sorted(steady_read_ms)
                conc_read_sorted = sorted(read_lat_ms)
                return {
                    "concurrent_claims_submitted": concurrency,
                    "concurrent_submit_errors": errors,
                    "submit_errors": errors,
                    "read_p50_ms": round(statistics.median(steady_sorted), 2),
                    "read_p95_ms": _pct(steady_sorted, 95.0),
                    "concurrent_read_p95_ms": _pct(conc_read_sorted, 95.0),
                    "submit_p50_ms": round(statistics.median(submit_sorted), 2),
                    "submit_p95_ms": _pct(submit_sorted, 95.0),
                    "worker_batch_target": process_batch,
                    "worker_batch_processed": drain_res.json().get("processed_count", 0),
                    "worker_batch_total_sec": drain_sec,
                    "memory_peak_mb": round((mem_peak - mem_before) / (1024 * 1024), 2),
                    "memory_current_mb": round((mem_cur - mem_before) / (1024 * 1024), 2),
                }
        finally:
            app.state.engine.dispose()


if __name__ == "__main__":
    print(json.dumps(run_concurrent_benchmark(concurrency=50, process_batch=20), indent=2))
