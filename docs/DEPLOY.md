# Docket EC2 Deployment Runbook

This runbook covers deploying Docket's hardened container stack (`nginx`, `frontend`, `api`, `worker`, `migrate`, `postgres`, `redis`) onto a single AWS EC2 instance (`t3.large`, 8 GB RAM, 30 GB `gp3` EBS + 2 GB swap).

## 1. Architecture & Persistence Summary

- **Vector store**: **FAISS** (`FaissPolicyVectorStore`), persisted at `/app/data/faiss/policies.index` on the Docker named volume `docket_data`. If the FAISS index file is missing after container replacement, it is rebuilt from PostgreSQL `policy_chunks` metadata.
- **Database & Checkpointer**: PostgreSQL 16 (`postgres_data` named volume), schema managed via **Alembic** (`migrate` container runs `alembic upgrade head` before `api` and `worker` start). LangGraph uses `PostgresSaver` (`langgraph-checkpoint-postgres`), automatically creating and managing its `checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, and `checkpoint_migrations` tables (ignored by `alembic check` in `alembic/env.py`).
- **Queue & cache**: Redis 7 (`redis_data` volume, AOF enabled, `noeviction`) for claim processing, policy ingestion queues, and distributed auth rate-limiting.
- **Object storage**: Private AWS S3 bucket accessed exclusively via the EC2 **IAM Instance Profile** (no static AWS access keys stored in `.env.prod`).
- **Reverse proxy**: `nginx` terminates HTTP/HTTPS, serves the SPA (`frontend`), proxies `/api/` to `api:8000` (with SSE buffering disabled on `/stream` and `/chat`), and blocks public access to `/api/v1/metrics`, `/docs`, `/redoc`, and `/openapi.json`.

## 2. AWS Prerequisites

1. **EC2 instance**:
   - Instance type: `t3.large` (2 vCPU, 8 GB RAM), Ubuntu 24.04 LTS.
   - Root volume: 30 GB `gp3`.
   - Security Group inbound rules: ONLY ports `80` and `443` (use **AWS SSM Session Manager** for shell access; do not leave SSH port 22 open to `0.0.0.0/0`). Never expose ports `5432`, `6379`, or `8000`.
2. **S3 bucket**:
   - Create private bucket (e.g. `docket-documents-<account-id>`), enable **Block Public Access**, default **SSE-S3** encryption, and versioning.
3. **IAM Instance Role**:
   - Attach an IAM role allowing `s3:GetObject`, `s3:PutObject`, `s3:ListBucket` scoped strictly to `arn:aws:s3:::<bucket>` and `arn:aws:s3:::<bucket>/claims/*` + `policies/*`, plus SSM permissions (`AmazonSSMManagedInstanceCore`).
4. **Swap safety net (recommended on 8 GB RAM host)**:
   ```bash
   sudo fallocate -l 2G /swapfile
   sudo chmod 600 /swapfile
   sudo mkswap /swapfile
   sudo swapon /swapfile
   echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
   ```

## 3. EC2 Bootstrap & First Deploy

1. Install Docker Engine + Docker Compose v2 plugin on the instance.
2. Clone the repository and create `.env.prod` from the template:
   ```bash
   cp .env.prod.example .env.prod
   chmod 600 .env.prod
   ```
   Fill in strong values for `SECRET_KEY`, `POSTGRES_PASSWORD`, `DATABASE_URL`, `S3_BUCKET_NAME`, `AWS_REGION`, and `CORS_ORIGINS`. Keep `COOKIE_SECURE=true` once HTTPS is active.
3. Start the minimal B1 stack:
   ```bash
   docker compose --env-file .env.prod up -d --build
   ```
4. Verify container health and migrations:
   ```bash
   docker compose ps
   docker compose logs --tail=50 migrate api worker nginx
   ```
5. Seed synthetic demo data (optional, idempotent):
   ```bash
   docker compose exec api python scripts/seed_demo.py
   ```
6. Run post-deploy smoke checks (via EC2 host or public domain):
   ```bash
   curl -fsS http://127.0.0.1/api/v1/healthz
   curl -fsS http://127.0.0.1/api/v1/readyz
   # Internal metrics must NOT be exposed publicly through nginx:
   test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1/api/v1/metrics)" = "404"
   ```

## 4. HTTPS Configuration

- **Option A (Cloudflare / ALB TLS termination)**: Put Cloudflare proxy (Full Strict / Flexible) or AWS ALB in front of EC2 with HTTPS certificate and forward to `nginx:80`. Keep `COOKIE_SECURE=true`.
- **Option B (On-host Nginx TLS via `deploy/nginx/nginx-ssl.conf`)**:
  `docker-compose.yml` mounts `./deploy/nginx/certs:/etc/nginx/certs:ro`. Swap in [deploy/nginx/nginx-ssl.conf](../deploy/nginx/nginx-ssl.conf) (which redirects `:80 -> https://`, enforces TLSv1.2/TLSv1.3, sets HSTS/`X-Content-Type-Options`/`X-Frame-Options`/`Permissions-Policy`, disables buffering on `/stream` and `/chat` SSE routes, rate-limits `/api/v1/auth/*` and `/api/*`, and returns `404` on `/api/v1/metrics`, `/docs`, `/redoc`, and `/openapi.json`):
  - **Real domain (Let's Encrypt / Certbot)**: Place `fullchain.pem` and `privkey.pem` into `deploy/nginx/certs/`.
  - **Self-signed certificate (IP-only capstone demo when no domain exists)**:
    ```bash
    ./deploy/nginx/generate-self-signed.sh
    cp deploy/nginx/nginx-ssl.conf deploy/nginx/nginx.conf
    docker compose --env-file .env.prod up -d --force-recreate nginx
    ```
  Keep `COOKIE_SECURE=true` once TLS is active; only set `COOKIE_SECURE=false` when testing raw HTTP on an IP without certificates.

## 5. CI/CD Deployment, Smoke Testing & Automatic Rollback

- Workflow [.github/workflows/deploy.yml](../.github/workflows/deploy.yml) validates Docker image builds (`deploy/docker/backend/Dockerfile` with `tesseract-ocr` + `poppler-utils`, and `deploy/docker/frontend/Dockerfile`) on every dispatch, and when `ENABLE_EC2_CD == 'true'` deploys via SSH and executes [scripts/smoke_test.sh](../scripts/smoke_test.sh).
- Direct on-host deploys can use [scripts/deploy_ec2.sh](../scripts/deploy_ec2.sh), which captures `PREV_SHA`, runs `docker compose --env-file .env.prod up -d --build`, checks `/api/v1/healthz`, `/api/v1/readyz`, `/api/v1/metrics` (`404`), `/docs` (`404`), and `/` (`200`), and automatically rolls back to `PREV_SHA` on failure.

## 6. Observability, Log Rotation & CloudWatch Alarms

- Docker containers configure `json-file` log rotation (`max-size: "25m"`, `max-file: "3"`) on `api` and `worker` cleanly so structured `structlog` JSON logs can be shipped by AWS CloudWatch Agent without exhausting EBS disk.
- Import [deploy/aws/cloudwatch-dashboard-alarms.json](../deploy/aws/cloudwatch-dashboard-alarms.json) to create dashboard `Docket-AIOps-Production`, 4 CloudWatch alarms (`Docket-High-5xx-Rate`, `Docket-DLQ-NonZero`, `Docket-Disk-High-80Pct`, `Docket-Memory-High-85Pct`), and the `$25/mo` AWS Budget alert template.
- See [docs/RUNBOOK.md](RUNBOOK.md) for alarm remediation, DLQ retry, chaos drills, and secret rotation.

## 7. Nightly Backups & Tested Restore Evidence

- Configure nightly cron on the EC2 host via [scripts/backup_restore.py](../scripts/backup_restore.py):
  ```cron
  0 2 * * * cd /opt/docket && docker compose exec -T api python scripts/backup_restore.py backup --out-dir /app/data/backups --s3-bucket "$S3_BUCKET_NAME" >> /var/log/docket-backup.log 2>&1
  ```
- **Verified Restore Drill Output (2026-12-11, isolated local drill)**:
  - `archive`: `docket-backup-20261211-182446.tar.gz`
  - `audit_chain_intact`: `true` (`audit_checked_count: 12`)
  - `row_counts`: `{"users": 3, "claims": 2, "policies": 1, "audit_events": 12}`
  - `faiss_restored`: `true`

## 8. Load & Performance Benchmarks

- **Offline 50-claim concurrent smoke benchmark** (`python scripts/run_load_benchmark.py`, single-process `TestClient` + local SQLite + deterministic fallback):
  - `concurrent_claims_submitted`: `50` (`concurrent_submit_errors`: `0`)
  - `read_p50_ms`: `42.53 ms`, `read_p95_ms`: `59.73 ms` (`< 300 ms` target)
  - `concurrent_read_p95_ms`: `890.68 ms` (reflects in-process `TestClient` portal + SQLite single-writer contention across 10 worker threads; multi-worker HTTP load on EC2 uses PostgreSQL + Locust)
  - `worker_batch_processed`: `20` claims in `17.446 s` (`< 30 s` target)
  - `memory_peak_mb`: `17.69 MB` (`memory_current_mb`: `17.2 MB`)
- **Live EC2 50-user Locust scenario** ([load/locustfile.py](../load/locustfile.py)):
  ```bash
  locust -f load/locustfile.py --headless -u 50 -r 10 --run-time 3m --host https://<EC2_HOST>
  ```

## 9. Local vs EC2 Verification & Security Scan Notes

- **Verified locally (Windows, no Docker daemon, no Tesseract daemon, offline fallback LLM)**:
  - Auth/RBAC + permission matrix across all roles x routes, Argon2id, httpOnly rotating refresh cookies + CSRF, idempotency keys, cursor pagination, Alembic SQLite round-trip, tamper-evident audit hash chain + immutability trigger, LangGraph interrupt/resume skipping OCR, parallel fan-out + `AgentFailure` graceful fallback, async SSE replay (`Last-Event-ID`), redacted `/trace`, worker crash recovery & DLQ retry, Policy RAG date filtering + citation verification, Claim Chat windowed memory & refusal guard, JSON Schema contract validation against all 23 frontend Zod schemas (`docs/FEATURES.md`: 23/23 `REAL`), `ruff` / `mypy` / `bandit` (0 Medium/High across 15,965 LOC), `eval.run` (204 claims), `run_load_benchmark.py` (50 claims), and isolated backup/restore drill.
  - **Dependency audit disclosure (`pip-audit`)**: `orjson 3.13.0` (pulled transitively by `langgraph-sdk 0.4.14` / `langsmith 0.16.10`) reports advisories `PYSEC-2026-4403..4406` with no upstream fixed release published on PyPI as of 2026-12-11 (`3.13.0` is latest). No direct application code parses untrusted JSON via `orjson` directly.
- **Must verify live on GitHub Actions & AWS EC2 host**:
  - Real `postgres:16-alpine` CI checks (`alembic upgrade/downgrade/upgrade`, PostgreSQL trigger/REVOKE audit immutability, cross-instance `PostgresSaver` interrupt/resume in `.github/workflows/backend.yml`).
  - Live `docker compose up -d --build` on `t3.large`, `tesseract-ocr` + `poppler-utils` OCR inside the Linux container on noisy scanned receipts, live S3 IAM Role upload/presign/download, live Gemini/OpenAI free-tier calls + Redis cache hit latency, live 50-user `locust` benchmark against Uvicorn + PostgreSQL, live `pg_dump`/`psql` restore drill, and live chaos failure-simulation UI demo.
  - **Capstone Evidence Screenshots Checklist**:
    1. EC2 `t3.large` instance summary + Security Group (`80`/`443` only) + IAM Role.
    2. Private S3 bucket properties (**Block Public Access** + **SSE-S3** + prefix objects).
    3. `docker compose ps` showing all containers `healthy` + `scripts/smoke_test.sh` pass.
    4. CloudWatch Dashboard (`Docket-AIOps-Production`) & configured alarms.
    5. Frontend Insights & Evaluation results + live Claim Trace showing `injected=true` chaos recovery.
