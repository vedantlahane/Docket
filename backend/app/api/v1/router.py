"""Aggregate v1 router assembling all Docket API endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from backend.app.api.v1 import (
    audit,
    auth,
    claims,
    documents,
    health,
    insights,
    intake,
    notifications,
    ops,
    org_config,
    policies,
    reviews,
    rules,
    telemetry,
    worker,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(auth.router)
api_v1_router.include_router(claims.router)
api_v1_router.include_router(documents.router)
api_v1_router.include_router(reviews.router)
api_v1_router.include_router(policies.router)
api_v1_router.include_router(org_config.router)
api_v1_router.include_router(intake.router)
api_v1_router.include_router(rules.router)
api_v1_router.include_router(notifications.router)
api_v1_router.include_router(audit.router)
api_v1_router.include_router(insights.router)
api_v1_router.include_router(ops.router)
api_v1_router.include_router(telemetry.router)
api_v1_router.include_router(worker.router)
