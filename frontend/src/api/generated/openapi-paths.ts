// Auto-generated from src/api/openapi.json. Do not edit manually.
export const OPENAPI_PATHS: Record<string, readonly string[]> = {
  "/api/v1/health": [
    "get"
  ],
  "/api/v1/healthz": [
    "get"
  ],
  "/api/v1/ready": [
    "get"
  ],
  "/api/v1/readyz": [
    "get"
  ],
  "/api/v1/auth/register": [
    "post"
  ],
  "/api/v1/auth/login": [
    "post"
  ],
  "/api/v1/auth/refresh": [
    "post"
  ],
  "/api/v1/auth/logout": [
    "post"
  ],
  "/api/v1/auth/me": [
    "get"
  ],
  "/api/v1/auth/bootstrap-status": [
    "get"
  ],
  "/api/v1/auth/bootstrap-admin": [
    "post"
  ],
  "/api/v1/auth/users": [
    "post"
  ],
  "/api/v1/claims": [
    "get",
    "post"
  ],
  "/api/v1/claims/{claim_id}": [
    "get"
  ],
  "/api/v1/claims/{claim_id}/findings": [
    "get"
  ],
  "/api/v1/claims/{claim_id}/trace": [
    "get"
  ],
  "/api/v1/claims/{claim_id}/stream": [
    "get"
  ],
  "/api/v1/claims/{claim_id}/process": [
    "post"
  ],
  "/api/v1/claims/{claim_id}/resume": [
    "post"
  ],
  "/api/v1/claims/{claim_id}/clarification-reply": [
    "post"
  ],
  "/api/v1/claims/{claim_id}/chat": [
    "get",
    "post"
  ],
  "/api/v1/claims/{claim_id}/documents": [
    "post"
  ],
  "/api/v1/documents/{document_id}": [
    "get"
  ],
  "/api/v1/claims/{claim_id}/documents/{document_id}": [
    "delete"
  ],
  "/api/v1/reviews/queue": [
    "get"
  ],
  "/api/v1/reviews/claims/{claim_id}/decision": [
    "post"
  ],
  "/api/v1/reviews/batch-approve": [
    "post"
  ],
  "/api/v1/reviews/claims/{claim_id}/manual-correction": [
    "post"
  ],
  "/api/v1/reviews/claims/{claim_id}/decisions": [
    "get"
  ],
  "/api/v1/policies": [
    "get",
    "post"
  ],
  "/api/v1/policies/{policy_id}": [
    "delete",
    "get"
  ],
  "/api/v1/policies/{policy_id}/chunks": [
    "post"
  ],
  "/api/v1/policies/search": [
    "post"
  ],
  "/api/v1/policies/{policy_id}/ingest": [
    "post"
  ],
  "/api/v1/policies/{policy_id}/deactivate": [
    "post"
  ],
  "/api/v1/policies/{policy_id}/activate": [
    "post"
  ],
  "/api/v1/rules": [
    "get",
    "post"
  ],
  "/api/v1/rules/{rule_id}": [
    "delete",
    "patch"
  ],
  "/api/v1/rules/{rule_id}/verify": [
    "post"
  ],
  "/api/v1/notifications": [
    "get"
  ],
  "/api/v1/notifications/{notification_id}/read": [
    "post"
  ],
  "/api/v1/audit/events": [
    "get"
  ],
  "/api/v1/audit/verify": [
    "get"
  ],
  "/api/v1/audit/export.csv": [
    "get"
  ],
  "/api/v1/insights": [
    "get"
  ],
  "/api/v1/insights/evaluations/run": [
    "post"
  ],
  "/api/v1/ops/jobs": [
    "get"
  ],
  "/api/v1/ops/jobs/{job_id}/retry": [
    "post"
  ],
  "/api/v1/ops/failure-simulation": [
    "get",
    "put"
  ],
  "/api/v1/ops/agent-metrics": [
    "get"
  ],
  "/api/v1/worker/drain": [
    "post"
  ],
  "/api/v1/worker/drain-policies": [
    "post"
  ]
};
