"""Locust load scenario simulating concurrent Docket users submitting and reviewing claims."""

from __future__ import annotations

import os
import random
import uuid

try:
    from locust import HttpUser, between, task
except ImportError:  # pragma: no cover - optional load dependency

    class HttpUser:  # type: ignore[no-redef]
        wait_time = None

    def between(_a: float, _b: float) -> None:
        return None

    def task(_weight: int = 1):  # type: ignore[no-untyped-def]
        def _dec(fn):  # type: ignore[no-untyped-def]
            return fn

        return _dec


class DocketAuditUser(HttpUser):
    """Models 50 concurrent employees & reviewers exercising API reads and claim submissions."""

    wait_time = between(0.2, 1.0)
    token: str = ""

    def on_start(self) -> None:
        email = os.getenv("DOCKET_LOAD_EMAIL", "reviewer@docket.local")
        password = os.getenv("DOCKET_LOAD_PASSWORD", "DocketDemo!2026")
        resp = self.client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": password},
        )
        if resp.status_code == 200:
            self.token = str(resp.json().get("access_token", ""))

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(3)
    def list_claims(self) -> None:
        self.client.get("/api/v1/claims?limit=20", headers=self._headers(), name="/api/v1/claims")

    @task(2)
    def list_review_queue(self) -> None:
        self.client.get(
            "/api/v1/reviews/queue?limit=20", headers=self._headers(), name="/api/v1/reviews/queue"
        )

    @task(2)
    def read_insights(self) -> None:
        self.client.get("/api/v1/insights", headers=self._headers(), name="/api/v1/insights")

    @task(2)
    def submit_claim(self) -> None:
        amount = round(random.uniform(18.0, 95.0), 2)
        tax = round(amount * 0.10, 2)
        total = round(amount + tax, 2)
        self.client.post(
            "/api/v1/claims",
            headers={**self._headers(), "Idempotency-Key": f"locust-{uuid.uuid4()}"},
            json={
                "vendor_name": f"Load Bistro {random.randint(1, 999)}",
                "invoice_number": f"LD-{random.randint(1000, 9999)}",
                "invoice_date": "2026-12-01",
                "currency": "USD",
                "subtotal": f"{amount:.2f}",
                "tax_amount": f"{tax:.2f}",
                "total_amount": f"{total:.2f}",
                "category": "meals",
                "enqueue_processing": True,
            },
            name="POST /api/v1/claims",
        )
