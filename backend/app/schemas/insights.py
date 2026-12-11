"""Strict camelCase Pydantic schemas for Insights metrics and Evaluation runner endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EvalRunStatus = Literal["idle", "running", "completed", "failed"]


class FlaggedSeriesPointOut(BaseModel):
    """Daily flagged-rate time series bucket for Insights chart."""

    model_config = ConfigDict(extra="forbid")

    date: str
    flaggedRate: float = Field(ge=0.0, le=1.0)
    totalClaims: int = Field(ge=0)


class InsightsMetricsOut(BaseModel):
    """Aggregate audit KPIs matching frontend `MetricSchema`."""

    model_config = ConfigDict(extra="forbid")

    claimsAudited: int = Field(ge=0)
    flaggedRate: float = Field(ge=0.0, le=1.0)
    duplicatesCaught: int = Field(ge=0)
    humanAgreementRate: float = Field(ge=0.0, le=1.0)
    medianLatencySec: float = Field(ge=0.0)
    costPerClaimInr: float = Field(ge=0.0)
    flaggedSeries: list[FlaggedSeriesPointOut]


class EvalRunCamelOut(BaseModel):
    """Persisted evaluation benchmark snapshot matching frontend `EvalResultSchema`."""

    model_config = ConfigDict(extra="forbid")

    id: str
    datasetName: str
    runDate: str
    duplicatePrecision: float = Field(ge=0.0, le=1.0)
    duplicateRecall: float = Field(ge=0.0, le=1.0)
    routingAccuracy: float = Field(ge=0.0, le=1.0)
    medianLatencySec: float = Field(ge=0.0)
    costPerClaimInr: float = Field(ge=0.0)
    status: EvalRunStatus
    progressPercent: float = Field(ge=0.0, le=100.0)


class InsightsSnapshotCamelOut(BaseModel):
    """Combined Insights response matching frontend `InsightsSnapshotSchema`."""

    model_config = ConfigDict(extra="forbid")

    metrics: InsightsMetricsOut
    latestEval: EvalRunCamelOut


class EvaluationRunIn(BaseModel):
    """Optional request payload for `POST /api/v1/insights/evaluations/run`."""

    model_config = ConfigDict(extra="forbid")

    datasetName: str | None = None
