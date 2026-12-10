"""Prometheus metrics registry and helper instruments."""

from __future__ import annotations

from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
)

METRICS_REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS_TOTAL = Counter(
    "docket_http_requests_total",
    "Total HTTP requests processed by the Docket API.",
    labelnames=("method", "path", "status_code"),
    registry=METRICS_REGISTRY,
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "docket_http_request_duration_seconds",
    "HTTP request latency histogram in seconds.",
    labelnames=("method", "path"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
    registry=METRICS_REGISTRY,
)

WORKFLOW_DURATION_SECONDS = Histogram(
    "docket_workflow_duration_seconds",
    "End-to-end claim workflow duration in seconds.",
    labelnames=("status",),
    buckets=(0.1, 0.5, 1.0, 2.5, 5.0, 10.0, 20.0, 30.0, 60.0),
    registry=METRICS_REGISTRY,
)

AGENT_DURATION_SECONDS = Histogram(
    "docket_agent_duration_seconds",
    "Per-agent execution duration in seconds.",
    labelnames=("agent", "status"),
    registry=METRICS_REGISTRY,
)

AGENT_RETRIES_TOTAL = Counter(
    "docket_agent_retries_total",
    "Total retries triggered by agents or worker jobs.",
    labelnames=("agent", "reason"),
    registry=METRICS_REGISTRY,
)

AGENT_FAILURES_TOTAL = Counter(
    "docket_agent_failures_total",
    "Total failures categorized by agent and error type.",
    labelnames=("agent", "error_type"),
    registry=METRICS_REGISTRY,
)

LLM_TOKENS_TOTAL = Counter(
    "docket_llm_tokens_total",
    "LLM tokens consumed by model and direction.",
    labelnames=("model", "direction"),
    registry=METRICS_REGISTRY,
)

LLM_COST_INR_TOTAL = Counter(
    "docket_llm_cost_inr_total",
    "Estimated LLM spend in INR by model.",
    labelnames=("model",),
    registry=METRICS_REGISTRY,
)

QUEUE_DEPTH = Gauge(
    "docket_queue_depth",
    "Current queue depth by queue name.",
    labelnames=("queue_name",),
    registry=METRICS_REGISTRY,
)

DLQ_SIZE = Gauge(
    "docket_dlq_size",
    "Current dead-letter queue size.",
    registry=METRICS_REGISTRY,
)


def render_prometheus_metrics() -> tuple[bytes, str]:
    """Serialize all Docket Prometheus metrics in exposition format."""
    return generate_latest(METRICS_REGISTRY), CONTENT_TYPE_LATEST
