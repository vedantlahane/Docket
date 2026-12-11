# Docket Operations Runbook (`docs/RUNBOOK.md`)

> Standard Operating Procedures for operating, recovering, backing up, rotating secrets, and debugging **Docket** on EC2 (`docker compose`).

---

## 1. Service Health & Telemetry Checks

| Endpoint | Auth / Access | Expected Output | Notes |
| --- | --- | --- | --- |
| `GET /api/v1/healthz` | Public | `200 OK` (`{"status": "ok"}`) | Liveness probe used by container healthchecks |
| `GET /api/v1/readyz` | Public | `200 OK` when DB, Redis, Storage, FAISS & cached LLM check succeed; `503` otherwise | Used by `scripts/smoke_test.sh` before traffic cutover |
| `GET /api/v1/metrics` | **Internal network only** (Nginx returns `404` externally) | Prometheus metrics exposition | Scrape only inside `docket` Docker bridge network |

Run the standard post-deploy smoke test against local HTTP/HTTPS proxy:

```bash
./scripts/smoke_test.sh "http://127.0.0.1"
```

---

## 2. Worker Crash Recovery & Queue Triage

### Automatic Crash Recovery on Startup
- `ClaimWorker` ([backend/app/worker/runner.py](../backend/app/worker/runner.py)) handles `SIGTERM`/`SIGINT` cleanly: finishes or checkpoints the active LangGraph node before exiting.
- On startup, the worker scans PostgreSQL for claims stuck in `processing` past the stale lock threshold (`worker_stuck_claim_timeout_seconds`) and re-enqueues them so LangGraph resumes from the last `PostgresSaver` checkpoint.
- If the persistent FAISS index file (`FAISS_INDEX_PATH`) is deleted or missing on disk, startup automatically rebuilds it from PostgreSQL `policy_chunks` rows (`rebuild_from_chunks`).

### Manual Dead-Letter Queue (DLQ) Inspection & Retry
1. List active/failed jobs via admin API (or UI **Ops & Monitoring** page):
   ```bash
   curl -sS -H "Authorization: Bearer $ADMIN_TOKEN" \
     "https://<EC2_HOST>/api/v1/ops/jobs?limit=50"
   ```
2. Inspect `error_summary` and `attempt_count` / `max_attempts`. Identify whether root cause was transient (e.g., temporary upstream rate limit / storage outage) or permanent (corrupt binary).
3. Once upstream is healthy, retry the job cleanly from its last checkpoint:
   ```bash
   curl -sS -X POST -H "Authorization: Bearer $ADMIN_TOKEN" \
     "https://<EC2_HOST>/api/v1/ops/jobs/<JOB_ID>/retry"
   ```
   This resets DLQ resolution metadata (`FailedJob`), transitions `JobRecord` back to queued, and re-enqueues the original idempotent payload.

---

## 3. Ephemeral Failure Simulation (Chaos Testing SOP)

Use this procedure to demonstrate **live resilient recovery** during reviews without polluting metrics or leaving faults active:

1. **Safety Guard**: `ChaosService` ([backend/app/services/chaos_service.py](../backend/app/services/chaos_service.py)) blocks enabling fault injection when `APP_ENV=production` unless `ALLOW_CHAOS_IN_PRODUCTION=true` is intentionally set for a controlled game-day window.
2. **Enable Temporary Fault Injection** (auto-expires after `CHAOS_TTL_SECONDS`, default `300s`):
   ```bash
   curl -sS -X PUT -H "Authorization: Bearer $ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"enabled": true, "agent": "policy_rag", "mode": "transient"}' \
     "https://<EC2_HOST>/api/v1/ops/failure-simulation"
   ```
3. **Submit a Claim & Observe**:
   - The claim retries `policy_rag` up to bounded attempts or falls back safely (`used_fallback=true`), completes the workflow instead of dropping findings, and tags trace rows with `injected=true` (`GET /api/v1/claims/<CLAIM_ID>/trace`).
   - Evaluation aggregations (`eval/`) automatically exclude `injected=true` traces.
4. **Disable Immediately After Demo**:
   ```bash
   curl -sS -X PUT -H "Authorization: Bearer $ADMIN_TOKEN" \
     -H "Content-Type: application/json" \
     -d '{"enabled": false, "agent": "policy_rag", "mode": "transient"}' \
     "https://<EC2_HOST>/api/v1/ops/failure-simulation"
   ```

---

## 4. Tamper-Evident Audit Chain Verification & Incident Response

Every audit log row stores `prev_hash` and `hash = SHA-256(canonical_json(row_without_hash) + prev_hash)`. Database triggers/grants forbid `UPDATE` and `DELETE`.

1. Verify chain integrity:
   ```bash
   curl -sS -H "Authorization: Bearer $ADMIN_TOKEN" \
     "https://<EC2_HOST>/api/v1/audit/verify"
   ```
2. Export CSV evidence for compliance review:
   ```bash
   curl -sS -H "Authorization: Bearer $ADMIN_TOKEN" \
     "https://<EC2_HOST>/api/v1/audit/export.csv" -o audit-export.csv
   ```
3. **If `intact` returns `false`**:
   - Stop accepting new write traffic (`docker compose stop api worker`), capture `firstBrokenEventId` from `/api/v1/audit/verify`, snapshot PostgreSQL immediately (`scripts/backup_restore.py backup`), and inspect AWS CloudWatch logs + RDS/EC2 IAM access logs around the timestamp of `firstBrokenEventId`.

---

## 5. Backup & Tested Restore Procedure

Managed via [scripts/backup_restore.py](../scripts/backup_restore.py). Archives bundle:
- PostgreSQL `pg_dump --clean --if-exists` SQL dump (or consistent SQLite `Connection.backup` in dev/test),
- Persisted FAISS vector index (`FAISS_INDEX_PATH`),
- Local S3 fallback directory (when applicable) + `manifest.json`.

### Commands
```bash
# Create local archive and optionally upload with SSE-S3 AES256 encryption:
uv run python scripts/backup_restore.py backup --out-dir deploy/backups --s3-bucket "$S3_BUCKET_NAME"

# Run isolated backup -> restore -> audit hash chain verification drill:
uv run python scripts/backup_restore.py verify-restore --out-dir deploy/backups

# Restore an explicit archive into current Settings database/volumes:
uv run python scripts/backup_restore.py restore --archive deploy/backups/docket-backup-YYYYMMDD-HHMMSS.tar.gz
```

### Verified Restore Drill Evidence (Captured 2026-12-11)
Executed end-to-end against seeded temporary state via `verify_backup_and_restore`:
```json
{
  "seed": { "fx_rates": 4, "users": 3, "policies": 1, "rules": 2, "claims": 2 },
  "restore": {
    "archive": "docket-backup-20261211-182446.tar.gz",
    "audit_chain_intact": true,
    "audit_checked_count": 12,
    "row_counts": { "users": 3, "claims": 2, "policies": 1, "audit_events": 12 },
    "faiss_restored": true
  }
}
```
> Run an additional live `pg_dump`/`psql` restore drill on the EC2 host after initial PostgreSQL deployment and save the output for the capstone evidence appendix.

---

## 6. Secret Rotation & Non-Prod Demo Reset

### Rotate JWT Signing Key (`SECRET_KEY`)
Revokes all active `refresh_tokens` rows in DB and writes a fresh 64-character cryptographic `SECRET_KEY` into the target env file:
```bash
uv run python scripts/rotate_secrets.py --env-file .env.prod
docker compose --env-file .env.prod restart api worker
```

### Reset Demo Environment (Blocked in Production)
Wipes storage/FAISS and drops/recreates schema before re-seeding demo users, policies, FX rates, and sample claims via [scripts/reset_demo.py](../scripts/reset_demo.py) (raises `RuntimeError` if `APP_ENV=production`):
```bash
uv run python scripts/reset_demo.py
```

---

## 7. CloudWatch Alarms Playbook

Telemetry templates are in [deploy/aws/cloudwatch-dashboard-alarms.json](../deploy/aws/cloudwatch-dashboard-alarms.json):

| Alarm Name | Trigger Condition | Immediate Action |
| --- | --- | --- |
| `Docket-High-5xx-Rate` | `HTTP5xxCount > 5` over 2 min | Check `docker compose logs --tail=200 api`, inspect `/api/v1/readyz`, rollback with `scripts/deploy_ec2.sh` if tied to recent deploy |
| `Docket-DLQ-NonZero` | `FailedJobsCount > 0` in 1 min | List `/api/v1/ops/jobs`, inspect error cause, fix downstream/LLM quota, retry job via `/api/v1/ops/jobs/{id}/retry` |
| `Docket-Disk-High-80Pct` | `disk_used_percent > 80%` | Prune old backup tarballs/Docker build cache (`docker system prune -f`), verify S3 backup offload succeeded |
| `Docket-Memory-High-85Pct` | `mem_used_percent > 85%` over 3 min | Check `docker stats`, verify compose `mem_limit` caps + 2 GB swap active, inspect `worker` RSS |
| **AWS Budget Alert** | Monthly spend >= 80% of `$25` | Verify no runaway external LLM retries; lower `LLM_DAILY_COST_CAP_INR` if needed to degrade safely to `needs_human` |
