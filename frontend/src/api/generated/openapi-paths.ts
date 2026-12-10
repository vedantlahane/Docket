// Auto-generated from src/api/openapi.json. Do not edit manually.
export const OPENAPI_PATHS: Record<string, readonly string[]> = {
  "/api/v1/health": [
    "get"
  ],
  "/api/v1/ready": [
    "get"
  ],
  "/api/v1/auth/register": [
    "post"
  ],
  "/api/v1/auth/login": [
    "post"
  ],
  "/api/v1/auth/me": [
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
  "/api/v1/claims/{claim_id}/process": [
    "post"
  ],
  "/api/v1/claims/{claim_id}/documents": [
    "post"
  ],
  "/api/v1/documents/{document_id}": [
    "get"
  ],
  "/api/v1/reviews/queue": [
    "get"
  ],
  "/api/v1/reviews/claims/{claim_id}/decision": [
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
  "/api/v1/rules": [
    "get",
    "post"
  ],
  "/api/v1/rules/{rule_id}": [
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
  "/api/v1/worker/drain": [
    "post"
  ],
  "/api/v1/worker/drain-policies": [
    "post"
  ]
};
