"""Strict camelCase Pydantic schemas for Ops Jobs, DLQ retry, and Chaos Failure Simulation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

JobType = Literal["claim_processing", "policy_ingestion"]
JobStatus = Literal["queued", "running", "completed", "retrying", "failed"]
FailureSimulationAgent = Literal["validation", "duplicate", "policy_rag", "synthesis"]
FailureSimulationMode = Literal["transient", "http_500", "timeout"]


class JobCamelOut(BaseModel):
    """Frontend JobSchema-compatible representation of a background worker job."""

    model_config = ConfigDict(extra="forbid")

    id: str
    jobType: JobType
    targetId: str
    targetLabel: str
    status: JobStatus
    attempts: int = Field(ge=0)
    maxRetries: int = Field(ge=1)
    error: str | None = None
    agent: str | None = None
    latencyMs: float = Field(ge=0.0)
    tokens: int = Field(ge=0)
    costInr: float = Field(ge=0.0)
    usedFallback: bool
    createdAt: str
    updatedAt: str


class JobsListCamelOut(BaseModel):
    """Response envelope for `GET /api/v1/ops/jobs`."""

    model_config = ConfigDict(extra="forbid")

    items: list[JobCamelOut]


class FailureSimulationConfigIn(BaseModel):
    """Request body for `PUT /api/v1/ops/failure-simulation`."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    agent: FailureSimulationAgent
    mode: FailureSimulationMode


class FailureSimulationConfigOut(BaseModel):
    """Response model for `GET` and `PUT /api/v1/ops/failure-simulation`."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool
    agent: FailureSimulationAgent
    mode: FailureSimulationMode


class AgentMetricBucketOut(BaseModel):
    """Per-agent execution latency, error, fallback, token, and INR cost totals."""

    model_config = ConfigDict(extra="forbid")

    agent: str
    runs: int = Field(ge=0)
    avgDurationMs: float = Field(ge=0.0)
    p95DurationMs: float = Field(ge=0.0)
    errorCount: int = Field(ge=0)
    fallbackCount: int = Field(ge=0)
    retriesTotal: int = Field(ge=0)
    tokensIn: int = Field(ge=0)
    tokensOut: int = Field(ge=0)
    costInr: float = Field(ge=0.0)


class AgentMetricsSummaryOut(BaseModel):
    """Observability summary returned by `GET /api/v1/ops/agent-metrics`."""

    model_config = ConfigDict(extra="forbid")

    totalRuns: int = Field(ge=0)
    totalTokens: int = Field(ge=0)
    totalCostInr: float = Field(ge=0.0)
    precheckSavedRuns: int = Field(ge=0)
    injectedRunsExcluded: int = Field(ge=0)
    agents: list[AgentMetricBucketOut]
