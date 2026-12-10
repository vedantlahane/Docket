# Backend API Gaps & Frontend Contracts

> Auto-generated from `frontend/src/api/schemas/` and `frontend/src/api/gaps-registry.ts` via `pnpm generate:docs`.
> Every `MOCK` endpoint below is live in MSW and defines the exact JSON contract expected from the FastAPI backend.

## Summary Table

| Feature Key | Method | Path | Purpose |
| --- | --- | --- | --- |
| `sse_stream` | `GET` | `/api/v1/claims/{claim_id}/stream` | Live claim processing SSE stream |
| `manual_correction_resume` | `POST` | `/api/v1/claims/{claim_id}/resume` | Resume LangGraph workflow after quality gate correction |
| `clarification_roundtrip` | `POST` | `/api/v1/claims/{claim_id}/clarification-reply` | Employee clarification reply with text and attachments |
| `policy_chat` | `GET` | `/api/v1/claims/{claim_id}/chat` | Claim-scoped policy Q&A history |
| `policy_chat` | `POST` | `/api/v1/claims/{claim_id}/chat` | Ask policy chat ('Why was this flagged?') |
| `workflow_trace` | `GET` | `/api/v1/claims/{claim_id}/trace` | Structured LangGraph execution trace |
| `failed_jobs_retry` | `GET` | `/api/v1/ops/jobs` | List worker and DLQ jobs |
| `failed_jobs_retry` | `POST` | `/api/v1/ops/jobs/{job_id}/retry` | Retry failed/DLQ job |
| `failure_simulation` | `PUT` | `/api/v1/ops/failure-simulation` | Get or update admin failure simulation switch |
| `insights_metrics` | `GET` | `/api/v1/insights` | Audit KPIs, flagged series, and evaluation snapshot |
| `eval_runner` | `POST` | `/api/v1/insights/evaluations/run` | Run evaluation benchmark suite |
| `audit_chain_verify` | `GET` | `/api/v1/audit/verify` | Verify append-only audit hash chain |
| `fast_lane_batch` | `POST` | `/api/v1/reviews/batch-approve` | Batch approve compliant claims |

## Endpoint Contracts

### `GET /api/v1/claims/{claim_id}/stream` — Live claim processing SSE stream

- **Feature flag**: `sse_stream`
- **Notes**: Emit SSE events as LangGraph advances through reading -> checking (validation, duplicate, policy_rag parallel agents) -> deciding -> quality_gate/done, including retry attempts and errors.

**Request Body**: None

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "claimId": {
      "type": "string"
    },
    "stage": {
      "type": "string",
      "enum": [
        "reading",
        "checking",
        "deciding",
        "quality_gate",
        "done",
        "error"
      ]
    },
    "agents": {
      "type": "object",
      "properties": {
        "validation": {
          "type": "string",
          "enum": [
            "pending",
            "running",
            "done",
            "retrying",
            "failed"
          ]
        },
        "duplicate": {
          "type": "string",
          "enum": [
            "pending",
            "running",
            "done",
            "retrying",
            "failed"
          ]
        },
        "policy_rag": {
          "type": "string",
          "enum": [
            "pending",
            "running",
            "done",
            "retrying",
            "failed"
          ]
        }
      },
      "required": [
        "validation",
        "duplicate",
        "policy_rag"
      ],
      "additionalProperties": false
    },
    "retryCount": {
      "type": "integer",
      "minimum": 0,
      "maximum": 9007199254740991
    },
    "maxRetries": {
      "type": "integer",
      "exclusiveMinimum": 0,
      "maximum": 9007199254740991
    },
    "message": {
      "type": "string"
    },
    "claimStatus": {
      "type": "string",
      "enum": [
        "submitted",
        "processing",
        "needs_manual_correction",
        "compliant",
        "needs_information",
        "non_compliant",
        "escalated",
        "approved",
        "rejected",
        "clarification_requested"
      ]
    },
    "error": {
      "type": [
        "string",
        "null"
      ]
    }
  },
  "required": [
    "claimId",
    "stage",
    "agents",
    "retryCount",
    "maxRetries",
    "message"
  ],
  "additionalProperties": false
}
```

### `POST /api/v1/claims/{claim_id}/resume` — Resume LangGraph workflow after quality gate correction

- **Feature flag**: `manual_correction_resume`
- **Notes**: Persist corrected fields, update ExtractedField confidence/bbox records, and immediately resume from LangGraph checkpoint rather than requiring a manual drain call.

**Request JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "vendorName": {
      "type": "string",
      "maxLength": 200
    },
    "invoiceNumber": {
      "type": "string",
      "maxLength": 100
    },
    "invoiceDate": {
      "type": "string"
    },
    "currency": {
      "type": "string",
      "minLength": 3,
      "maxLength": 3
    },
    "subtotal": {
      "type": "number",
      "minimum": 0
    },
    "taxAmount": {
      "type": "number",
      "minimum": 0
    },
    "totalAmount": {
      "type": "number",
      "minimum": 0
    },
    "category": {
      "type": "string",
      "minLength": 1,
      "maxLength": 64
    },
    "notes": {
      "type": "string",
      "maxLength": 2000
    },
    "requeueProcessing": {
      "default": true,
      "type": "boolean"
    }
  },
  "required": [
    "requeueProcessing"
  ],
  "additionalProperties": false
}
```

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "id": {
      "type": "string"
    },
    "claimNumber": {
      "type": "string"
    },
    "submitterId": {
      "type": "string"
    },
    "submitterName": {
      "type": "string"
    },
    "status": {
      "type": "string",
      "enum": [
        "submitted",
        "processing",
        "needs_manual_correction",
        "compliant",
        "needs_information",
        "non_compliant",
        "escalated",
        "approved",
        "rejected",
        "clarification_requested"
      ]
    },
    "riskLevel": {
      "anyOf": [
        {
          "type": "string",
          "enum": [
            "low",
            "medium",
            "high",
            "critical"
          ]
        },
        {
          "type": "null"
        }
      ]
    },
    "vendorName": {
      "type": [
        "string",
        "null"
      ]
    },
    "invoiceNumber": {
      "type": [
        "string",
        "null"
      ]
    },
    "invoiceDate": {
      "type": [
        "string",
        "null"
      ]
    },
    "currency": {
      "type": "string",
      "minLength": 3,
      "maxLength": 3
    },
    "totalAmount": {
      "type": "number",
      "minimum": 0
    },
    "category": {
      "type": "string"
    },
    "aiSummary": {
      "type": [
        "string",
        "null"
      ]
    },
    "aiConfidence": {
      "anyOf": [
        {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        {
          "type": "null"
        }
      ]
    },
    "recommendedAction": {
      "anyOf": [
        {
          "type": "string",
          "enum": [
            "approve",
            "reject",
            "request_clarification",
            "escalate"
          ]
        },
        {
          "type": "null"
        }
      ]
    },
    "verdict": {
      "type": [
        "string",
        "null"
      ]
    },
    "createdAt": {
      "type": "string"
    },
    "updatedAt": {
      "type": "string"
    },
    "idempotencyKey": {
      "type": [
        "string",
        "null"
      ]
    },
    "subtotal": {
      "type": "number",
      "minimum": 0
    },
    "taxAmount": {
      "type": "number",
      "minimum": 0
    },
    "description": {
      "type": [
        "string",
        "null"
      ]
    },
    "department": {
      "type": [
        "string",
        "null"
      ]
    },
    "fingerprint": {
      "type": [
        "string",
        "null"
      ]
    },
    "passedQualityGate": {
      "type": "boolean"
    },
    "missingFields": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "ocrConfidence": {
      "anyOf": [
        {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        {
          "type": "null"
        }
      ]
    },
    "clarificationQuestion": {
      "type": [
        "string",
        "null"
      ]
    },
    "lineItems": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "description": {
            "type": "string"
          },
          "quantity": {
            "type": "number",
            "exclusiveMinimum": 0
          },
          "unitPrice": {
            "type": "number",
            "minimum": 0
          },
          "amount": {
            "type": "number",
            "minimum": 0
          },
          "category": {
            "type": [
              "string",
              "null"
            ]
          }
        },
        "required": [
          "id",
          "description",
          "quantity",
          "unitPrice",
          "amount",
          "category"
        ],
        "additionalProperties": false
      }
    },
    "documents": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "claimId": {
            "type": "string"
          },
          "filename": {
            "type": "string"
          },
          "contentType": {
            "type": "string"
          },
          "sizeBytes": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "sha256Checksum": {
            "type": "string"
          },
          "storageKey": {
            "type": "string"
          },
          "documentType": {
            "type": "string",
            "enum": [
              "invoice",
              "reimbursement_form",
              "supporting"
            ]
          },
          "createdAt": {
            "type": "string"
          },
          "previewUrl": {
            "type": "string"
          }
        },
        "required": [
          "id",
          "claimId",
          "filename",
          "contentType",
          "sizeBytes",
          "sha256Checksum",
          "storageKey",
          "documentType",
          "createdAt"
        ],
        "additionalProperties": false
      }
    },
    "extractedFields": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "key": {
            "type": "string"
          },
          "label": {
            "type": "string"
          },
          "value": {
            "type": [
              "string",
              "null"
            ]
          },
          "confidence": {
            "type": "number",
            "minimum": 0,
            "maximum": 1
          },
          "bbox": {
            "anyOf": [
              {
                "type": "object",
                "properties": {
                  "page": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 9007199254740991
                  },
                  "x": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  },
                  "y": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  },
                  "width": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  },
                  "height": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  }
                },
                "required": [
                  "page",
                  "x",
                  "y",
                  "width",
                  "height"
                ],
                "additionalProperties": false
              },
              {
                "type": "null"
              }
            ]
          },
          "required": {
            "default": true,
            "type": "boolean"
          }
        },
        "required": [
          "key",
          "label",
          "value",
          "confidence",
          "bbox",
          "required"
        ],
        "additionalProperties": false
      }
    }
  },
  "required": [
    "id",
    "claimNumber",
    "submitterId",
    "submitterName",
    "status",
    "riskLevel",
    "vendorName",
    "invoiceNumber",
    "invoiceDate",
    "currency",
    "totalAmount",
    "category",
    "aiSummary",
    "aiConfidence",
    "recommendedAction",
    "verdict",
    "createdAt",
    "updatedAt",
    "idempotencyKey",
    "subtotal",
    "taxAmount",
    "description",
    "department",
    "fingerprint",
    "passedQualityGate",
    "missingFields",
    "ocrConfidence",
    "clarificationQuestion",
    "lineItems",
    "documents",
    "extractedFields"
  ],
  "additionalProperties": false
}
```

### `POST /api/v1/claims/{claim_id}/clarification-reply` — Employee clarification reply with text and attachments

- **Feature flag**: `clarification_roundtrip`
- **Notes**: Allow claim submitter to reply to clarification_requested with explanatory text and optional uploaded document IDs without forcing scalar field edits, then return claim to review queue.

**Request JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "message": {
      "type": "string",
      "minLength": 1,
      "maxLength": 2000
    },
    "documentIds": {
      "default": [],
      "type": "array",
      "items": {
        "type": "string"
      }
    }
  },
  "required": [
    "message",
    "documentIds"
  ],
  "additionalProperties": false
}
```

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "id": {
      "type": "string"
    },
    "claimNumber": {
      "type": "string"
    },
    "submitterId": {
      "type": "string"
    },
    "submitterName": {
      "type": "string"
    },
    "status": {
      "type": "string",
      "enum": [
        "submitted",
        "processing",
        "needs_manual_correction",
        "compliant",
        "needs_information",
        "non_compliant",
        "escalated",
        "approved",
        "rejected",
        "clarification_requested"
      ]
    },
    "riskLevel": {
      "anyOf": [
        {
          "type": "string",
          "enum": [
            "low",
            "medium",
            "high",
            "critical"
          ]
        },
        {
          "type": "null"
        }
      ]
    },
    "vendorName": {
      "type": [
        "string",
        "null"
      ]
    },
    "invoiceNumber": {
      "type": [
        "string",
        "null"
      ]
    },
    "invoiceDate": {
      "type": [
        "string",
        "null"
      ]
    },
    "currency": {
      "type": "string",
      "minLength": 3,
      "maxLength": 3
    },
    "totalAmount": {
      "type": "number",
      "minimum": 0
    },
    "category": {
      "type": "string"
    },
    "aiSummary": {
      "type": [
        "string",
        "null"
      ]
    },
    "aiConfidence": {
      "anyOf": [
        {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        {
          "type": "null"
        }
      ]
    },
    "recommendedAction": {
      "anyOf": [
        {
          "type": "string",
          "enum": [
            "approve",
            "reject",
            "request_clarification",
            "escalate"
          ]
        },
        {
          "type": "null"
        }
      ]
    },
    "verdict": {
      "type": [
        "string",
        "null"
      ]
    },
    "createdAt": {
      "type": "string"
    },
    "updatedAt": {
      "type": "string"
    },
    "idempotencyKey": {
      "type": [
        "string",
        "null"
      ]
    },
    "subtotal": {
      "type": "number",
      "minimum": 0
    },
    "taxAmount": {
      "type": "number",
      "minimum": 0
    },
    "description": {
      "type": [
        "string",
        "null"
      ]
    },
    "department": {
      "type": [
        "string",
        "null"
      ]
    },
    "fingerprint": {
      "type": [
        "string",
        "null"
      ]
    },
    "passedQualityGate": {
      "type": "boolean"
    },
    "missingFields": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "ocrConfidence": {
      "anyOf": [
        {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        {
          "type": "null"
        }
      ]
    },
    "clarificationQuestion": {
      "type": [
        "string",
        "null"
      ]
    },
    "lineItems": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "description": {
            "type": "string"
          },
          "quantity": {
            "type": "number",
            "exclusiveMinimum": 0
          },
          "unitPrice": {
            "type": "number",
            "minimum": 0
          },
          "amount": {
            "type": "number",
            "minimum": 0
          },
          "category": {
            "type": [
              "string",
              "null"
            ]
          }
        },
        "required": [
          "id",
          "description",
          "quantity",
          "unitPrice",
          "amount",
          "category"
        ],
        "additionalProperties": false
      }
    },
    "documents": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "claimId": {
            "type": "string"
          },
          "filename": {
            "type": "string"
          },
          "contentType": {
            "type": "string"
          },
          "sizeBytes": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "sha256Checksum": {
            "type": "string"
          },
          "storageKey": {
            "type": "string"
          },
          "documentType": {
            "type": "string",
            "enum": [
              "invoice",
              "reimbursement_form",
              "supporting"
            ]
          },
          "createdAt": {
            "type": "string"
          },
          "previewUrl": {
            "type": "string"
          }
        },
        "required": [
          "id",
          "claimId",
          "filename",
          "contentType",
          "sizeBytes",
          "sha256Checksum",
          "storageKey",
          "documentType",
          "createdAt"
        ],
        "additionalProperties": false
      }
    },
    "extractedFields": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "key": {
            "type": "string"
          },
          "label": {
            "type": "string"
          },
          "value": {
            "type": [
              "string",
              "null"
            ]
          },
          "confidence": {
            "type": "number",
            "minimum": 0,
            "maximum": 1
          },
          "bbox": {
            "anyOf": [
              {
                "type": "object",
                "properties": {
                  "page": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 9007199254740991
                  },
                  "x": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  },
                  "y": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  },
                  "width": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  },
                  "height": {
                    "type": "number",
                    "minimum": 0,
                    "maximum": 1
                  }
                },
                "required": [
                  "page",
                  "x",
                  "y",
                  "width",
                  "height"
                ],
                "additionalProperties": false
              },
              {
                "type": "null"
              }
            ]
          },
          "required": {
            "default": true,
            "type": "boolean"
          }
        },
        "required": [
          "key",
          "label",
          "value",
          "confidence",
          "bbox",
          "required"
        ],
        "additionalProperties": false
      }
    }
  },
  "required": [
    "id",
    "claimNumber",
    "submitterId",
    "submitterName",
    "status",
    "riskLevel",
    "vendorName",
    "invoiceNumber",
    "invoiceDate",
    "currency",
    "totalAmount",
    "category",
    "aiSummary",
    "aiConfidence",
    "recommendedAction",
    "verdict",
    "createdAt",
    "updatedAt",
    "idempotencyKey",
    "subtotal",
    "taxAmount",
    "description",
    "department",
    "fingerprint",
    "passedQualityGate",
    "missingFields",
    "ocrConfidence",
    "clarificationQuestion",
    "lineItems",
    "documents",
    "extractedFields"
  ],
  "additionalProperties": false
}
```

### `GET /api/v1/claims/{claim_id}/chat` — Claim-scoped policy Q&A history

- **Feature flag**: `policy_chat`
- **Notes**: Return persisted conversation memory for a claim.

**Request Body**: None

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "messages": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "claimId": {
            "type": "string"
          },
          "role": {
            "type": "string",
            "enum": [
              "user",
              "assistant"
            ]
          },
          "content": {
            "type": "string"
          },
          "citations": {
            "default": [],
            "type": "array",
            "items": {
              "type": "object",
              "properties": {
                "policyId": {
                  "type": "string"
                },
                "document": {
                  "type": "string"
                },
                "section": {
                  "type": "string"
                },
                "page": {
                  "type": "integer",
                  "minimum": 1,
                  "maximum": 9007199254740991
                },
                "version": {
                  "type": "string"
                },
                "effectiveDate": {
                  "type": "string"
                },
                "excerpt": {
                  "type": "string"
                },
                "citedSpan": {
                  "type": "string"
                },
                "chunkId": {
                  "type": "string"
                },
                "inForceOnClaimDate": {
                  "type": "boolean"
                }
              },
              "required": [
                "policyId",
                "document",
                "section",
                "page",
                "version",
                "effectiveDate",
                "excerpt"
              ],
              "additionalProperties": false
            }
          },
          "createdAt": {
            "type": "string"
          }
        },
        "required": [
          "id",
          "claimId",
          "role",
          "content",
          "citations",
          "createdAt"
        ],
        "additionalProperties": false
      }
    }
  },
  "required": [
    "messages"
  ],
  "additionalProperties": false
}
```

### `POST /api/v1/claims/{claim_id}/chat` — Ask policy chat ('Why was this flagged?')

- **Feature flag**: `policy_chat`
- **Notes**: Answer reviewer/employee questions grounded in claim findings and FAISS policy chunks with PolicyCitation references (supports SSE streaming or JSON response).

**Request JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "question": {
      "type": "string",
      "minLength": 1,
      "maxLength": 1000
    }
  },
  "required": [
    "question"
  ],
  "additionalProperties": false
}
```

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "message": {
      "type": "object",
      "properties": {
        "id": {
          "type": "string"
        },
        "claimId": {
          "type": "string"
        },
        "role": {
          "type": "string",
          "enum": [
            "user",
            "assistant"
          ]
        },
        "content": {
          "type": "string"
        },
        "citations": {
          "default": [],
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "policyId": {
                "type": "string"
              },
              "document": {
                "type": "string"
              },
              "section": {
                "type": "string"
              },
              "page": {
                "type": "integer",
                "minimum": 1,
                "maximum": 9007199254740991
              },
              "version": {
                "type": "string"
              },
              "effectiveDate": {
                "type": "string"
              },
              "excerpt": {
                "type": "string"
              },
              "citedSpan": {
                "type": "string"
              },
              "chunkId": {
                "type": "string"
              },
              "inForceOnClaimDate": {
                "type": "boolean"
              }
            },
            "required": [
              "policyId",
              "document",
              "section",
              "page",
              "version",
              "effectiveDate",
              "excerpt"
            ],
            "additionalProperties": false
          }
        },
        "createdAt": {
          "type": "string"
        }
      },
      "required": [
        "id",
        "claimId",
        "role",
        "content",
        "citations",
        "createdAt"
      ],
      "additionalProperties": false
    }
  },
  "required": [
    "message"
  ],
  "additionalProperties": false
}
```

### `GET /api/v1/claims/{claim_id}/trace` — Structured LangGraph execution trace

- **Feature flag**: `workflow_trace`
- **Notes**: Expose full per-step timeline including startedAt, tool name, durationMs, tokensIn, tokensOut, retries, error, model, usedFallback, parallelGroup, and sanitized input/output previews.

**Request Body**: None

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "claimId": {
      "type": "string"
    },
    "threadId": {
      "type": "string"
    },
    "totalDurationMs": {
      "type": "number",
      "minimum": 0
    },
    "totalTokens": {
      "type": "integer",
      "minimum": 0,
      "maximum": 9007199254740991
    },
    "totalCostInr": {
      "type": "number",
      "minimum": 0
    },
    "steps": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "agent": {
            "type": "string"
          },
          "tool": {
            "type": "string"
          },
          "startedAt": {
            "type": "string"
          },
          "durationMs": {
            "type": "number",
            "minimum": 0
          },
          "tokensIn": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "tokensOut": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "retries": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "error": {
            "type": [
              "string",
              "null"
            ]
          },
          "model": {
            "type": [
              "string",
              "null"
            ]
          },
          "usedFallback": {
            "type": "boolean"
          },
          "parallelGroup": {
            "type": [
              "string",
              "null"
            ]
          },
          "inputPreview": {
            "type": [
              "string",
              "null"
            ]
          },
          "outputPreview": {
            "type": [
              "string",
              "null"
            ]
          }
        },
        "required": [
          "id",
          "agent",
          "tool",
          "startedAt",
          "durationMs",
          "tokensIn",
          "tokensOut",
          "retries",
          "error",
          "model",
          "usedFallback"
        ],
        "additionalProperties": false
      }
    }
  },
  "required": [
    "claimId",
    "threadId",
    "totalDurationMs",
    "totalTokens",
    "totalCostInr",
    "steps"
  ],
  "additionalProperties": false
}
```

### `GET /api/v1/ops/jobs` — List worker and DLQ jobs

- **Feature flag**: `failed_jobs_retry`
- **Notes**: Admin endpoint returning recent worker runs and dead-letter queue entries with latency, tokens, cost, retries, and error message.

**Request Body**: None

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "items": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "jobType": {
            "type": "string",
            "enum": [
              "claim_processing",
              "policy_ingestion"
            ]
          },
          "targetId": {
            "type": "string"
          },
          "targetLabel": {
            "type": "string"
          },
          "status": {
            "type": "string",
            "enum": [
              "queued",
              "running",
              "completed",
              "retrying",
              "failed"
            ]
          },
          "attempts": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "maxRetries": {
            "type": "integer",
            "exclusiveMinimum": 0,
            "maximum": 9007199254740991
          },
          "error": {
            "type": [
              "string",
              "null"
            ]
          },
          "agent": {
            "type": [
              "string",
              "null"
            ]
          },
          "latencyMs": {
            "type": "number",
            "minimum": 0
          },
          "tokens": {
            "type": "integer",
            "minimum": 0,
            "maximum": 9007199254740991
          },
          "costInr": {
            "type": "number",
            "minimum": 0
          },
          "usedFallback": {
            "type": "boolean"
          },
          "createdAt": {
            "type": "string"
          },
          "updatedAt": {
            "type": "string"
          }
        },
        "required": [
          "id",
          "jobType",
          "targetId",
          "targetLabel",
          "status",
          "attempts",
          "maxRetries",
          "error",
          "agent",
          "latencyMs",
          "tokens",
          "costInr",
          "usedFallback",
          "createdAt",
          "updatedAt"
        ],
        "additionalProperties": false
      }
    }
  },
  "required": [
    "items"
  ],
  "additionalProperties": false
}
```

### `POST /api/v1/ops/jobs/{job_id}/retry` — Retry failed/DLQ job

- **Feature flag**: `failed_jobs_retry`
- **Notes**: Re-enqueue a failed DLQ job and reset retry tracking cleanly.

**Request Body**: None

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "id": {
      "type": "string"
    },
    "jobType": {
      "type": "string",
      "enum": [
        "claim_processing",
        "policy_ingestion"
      ]
    },
    "targetId": {
      "type": "string"
    },
    "targetLabel": {
      "type": "string"
    },
    "status": {
      "type": "string",
      "enum": [
        "queued",
        "running",
        "completed",
        "retrying",
        "failed"
      ]
    },
    "attempts": {
      "type": "integer",
      "minimum": 0,
      "maximum": 9007199254740991
    },
    "maxRetries": {
      "type": "integer",
      "exclusiveMinimum": 0,
      "maximum": 9007199254740991
    },
    "error": {
      "type": [
        "string",
        "null"
      ]
    },
    "agent": {
      "type": [
        "string",
        "null"
      ]
    },
    "latencyMs": {
      "type": "number",
      "minimum": 0
    },
    "tokens": {
      "type": "integer",
      "minimum": 0,
      "maximum": 9007199254740991
    },
    "costInr": {
      "type": "number",
      "minimum": 0
    },
    "usedFallback": {
      "type": "boolean"
    },
    "createdAt": {
      "type": "string"
    },
    "updatedAt": {
      "type": "string"
    }
  },
  "required": [
    "id",
    "jobType",
    "targetId",
    "targetLabel",
    "status",
    "attempts",
    "maxRetries",
    "error",
    "agent",
    "latencyMs",
    "tokens",
    "costInr",
    "usedFallback",
    "createdAt",
    "updatedAt"
  ],
  "additionalProperties": false
}
```

### `PUT /api/v1/ops/failure-simulation` — Get or update admin failure simulation switch

- **Feature flag**: `failure_simulation`
- **Notes**: Toggle fault injection on a selected agent (validation, duplicate, policy_rag, synthesis) to demonstrate retries and deterministic fallback LLM behavior.

**Request JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "enabled": {
      "type": "boolean"
    },
    "agent": {
      "type": "string",
      "enum": [
        "validation",
        "duplicate",
        "policy_rag",
        "synthesis"
      ]
    },
    "mode": {
      "type": "string",
      "enum": [
        "transient",
        "http_500",
        "timeout"
      ]
    }
  },
  "required": [
    "enabled",
    "agent",
    "mode"
  ],
  "additionalProperties": false
}
```

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "enabled": {
      "type": "boolean"
    },
    "agent": {
      "type": "string",
      "enum": [
        "validation",
        "duplicate",
        "policy_rag",
        "synthesis"
      ]
    },
    "mode": {
      "type": "string",
      "enum": [
        "transient",
        "http_500",
        "timeout"
      ]
    }
  },
  "required": [
    "enabled",
    "agent",
    "mode"
  ],
  "additionalProperties": false
}
```

### `GET /api/v1/insights` — Audit KPIs, flagged series, and evaluation snapshot

- **Feature flag**: `insights_metrics`
- **Notes**: Return claimsAudited, flaggedRate, duplicatesCaught, humanAgreementRate, flaggedSeries, and latest evaluation precision/recall/routing accuracy/cost.

**Request Body**: None

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "metrics": {
      "type": "object",
      "properties": {
        "claimsAudited": {
          "type": "integer",
          "minimum": 0,
          "maximum": 9007199254740991
        },
        "flaggedRate": {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        "duplicatesCaught": {
          "type": "integer",
          "minimum": 0,
          "maximum": 9007199254740991
        },
        "humanAgreementRate": {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        "medianLatencySec": {
          "type": "number",
          "minimum": 0
        },
        "costPerClaimInr": {
          "type": "number",
          "minimum": 0
        },
        "flaggedSeries": {
          "type": "array",
          "items": {
            "type": "object",
            "properties": {
              "date": {
                "type": "string"
              },
              "flaggedRate": {
                "type": "number",
                "minimum": 0,
                "maximum": 1
              },
              "totalClaims": {
                "type": "integer",
                "minimum": 0,
                "maximum": 9007199254740991
              }
            },
            "required": [
              "date",
              "flaggedRate",
              "totalClaims"
            ],
            "additionalProperties": false
          }
        }
      },
      "required": [
        "claimsAudited",
        "flaggedRate",
        "duplicatesCaught",
        "humanAgreementRate",
        "medianLatencySec",
        "costPerClaimInr",
        "flaggedSeries"
      ],
      "additionalProperties": false
    },
    "latestEval": {
      "type": "object",
      "properties": {
        "id": {
          "type": "string"
        },
        "datasetName": {
          "type": "string"
        },
        "runDate": {
          "type": "string"
        },
        "duplicatePrecision": {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        "duplicateRecall": {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        "routingAccuracy": {
          "type": "number",
          "minimum": 0,
          "maximum": 1
        },
        "medianLatencySec": {
          "type": "number",
          "minimum": 0
        },
        "costPerClaimInr": {
          "type": "number",
          "minimum": 0
        },
        "status": {
          "type": "string",
          "enum": [
            "idle",
            "running",
            "completed",
            "failed"
          ]
        },
        "progressPercent": {
          "type": "number",
          "minimum": 0,
          "maximum": 100
        }
      },
      "required": [
        "id",
        "datasetName",
        "runDate",
        "duplicatePrecision",
        "duplicateRecall",
        "routingAccuracy",
        "medianLatencySec",
        "costPerClaimInr",
        "status",
        "progressPercent"
      ],
      "additionalProperties": false
    }
  },
  "required": [
    "metrics",
    "latestEval"
  ],
  "additionalProperties": false
}
```

### `POST /api/v1/insights/evaluations/run` — Run evaluation benchmark suite

- **Feature flag**: `eval_runner`
- **Notes**: Trigger an evaluation run over the labeled claim benchmark and report progress/results.

**Request JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "datasetName": {
      "type": "string"
    }
  },
  "additionalProperties": false
}
```

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "id": {
      "type": "string"
    },
    "datasetName": {
      "type": "string"
    },
    "runDate": {
      "type": "string"
    },
    "duplicatePrecision": {
      "type": "number",
      "minimum": 0,
      "maximum": 1
    },
    "duplicateRecall": {
      "type": "number",
      "minimum": 0,
      "maximum": 1
    },
    "routingAccuracy": {
      "type": "number",
      "minimum": 0,
      "maximum": 1
    },
    "medianLatencySec": {
      "type": "number",
      "minimum": 0
    },
    "costPerClaimInr": {
      "type": "number",
      "minimum": 0
    },
    "status": {
      "type": "string",
      "enum": [
        "idle",
        "running",
        "completed",
        "failed"
      ]
    },
    "progressPercent": {
      "type": "number",
      "minimum": 0,
      "maximum": 100
    }
  },
  "required": [
    "id",
    "datasetName",
    "runDate",
    "duplicatePrecision",
    "duplicateRecall",
    "routingAccuracy",
    "medianLatencySec",
    "costPerClaimInr",
    "status",
    "progressPercent"
  ],
  "additionalProperties": false
}
```

### `GET /api/v1/audit/verify` — Verify append-only audit hash chain

- **Feature flag**: `audit_chain_verify`
- **Notes**: Add hash and prevHash columns to AuditEvent and verify cryptographic SHA-256 chain integrity across all events.

**Request Body**: None

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "intact": {
      "type": "boolean"
    },
    "checkedCount": {
      "type": "integer",
      "minimum": 0,
      "maximum": 9007199254740991
    },
    "brokenEventId": {
      "type": [
        "string",
        "null"
      ]
    },
    "brokenReason": {
      "type": [
        "string",
        "null"
      ]
    }
  },
  "required": [
    "intact",
    "checkedCount",
    "brokenEventId",
    "brokenReason"
  ],
  "additionalProperties": false
}
```

### `POST /api/v1/reviews/batch-approve` — Batch approve compliant claims

- **Feature flag**: `fast_lane_batch`
- **Notes**: Atomically approve multiple compliant claims in a single reviewer action and emit audit events/notifications.

**Request JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "claimIds": {
      "minItems": 1,
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "notes": {
      "type": "string",
      "maxLength": 500
    }
  },
  "required": [
    "claimIds"
  ],
  "additionalProperties": false
}
```

**Response JSON Schema**:

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "type": "object",
  "properties": {
    "approvedIds": {
      "type": "array",
      "items": {
        "type": "string"
      }
    },
    "totalAmount": {
      "type": "number",
      "minimum": 0
    },
    "currency": {
      "type": "string",
      "minLength": 3,
      "maxLength": 3
    },
    "decisions": {
      "type": "array",
      "items": {
        "type": "object",
        "properties": {
          "id": {
            "type": "string"
          },
          "claimId": {
            "type": "string"
          },
          "reviewerId": {
            "type": "string"
          },
          "reviewerName": {
            "type": "string"
          },
          "action": {
            "type": "string",
            "enum": [
              "approve",
              "reject",
              "request_clarification",
              "escalate",
              "manual_correction"
            ]
          },
          "previousStatus": {
            "type": "string",
            "enum": [
              "submitted",
              "processing",
              "needs_manual_correction",
              "compliant",
              "needs_information",
              "non_compliant",
              "escalated",
              "approved",
              "rejected",
              "clarification_requested"
            ]
          },
          "newStatus": {
            "type": "string",
            "enum": [
              "submitted",
              "processing",
              "needs_manual_correction",
              "compliant",
              "needs_information",
              "non_compliant",
              "escalated",
              "approved",
              "rejected",
              "clarification_requested"
            ]
          },
          "notes": {
            "type": [
              "string",
              "null"
            ]
          },
          "correctedFields": {
            "anyOf": [
              {
                "type": "object",
                "propertyNames": {
                  "type": "string"
                },
                "additionalProperties": {}
              },
              {
                "type": "null"
              }
            ]
          },
          "createdAt": {
            "type": "string"
          }
        },
        "required": [
          "id",
          "claimId",
          "reviewerId",
          "action",
          "previousStatus",
          "newStatus",
          "notes",
          "correctedFields",
          "createdAt"
        ],
        "additionalProperties": false
      }
    }
  },
  "required": [
    "approvedIds",
    "totalAmount",
    "currency",
    "decisions"
  ],
  "additionalProperties": false
}
```
