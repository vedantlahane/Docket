# Docket EC2 Deployment Runbook (Milestone B1+)

This runbook covers deploying Docket's container stack (`nginx`, `frontend`, `api`, `worker`, `postgres`, `redis`) onto a single AWS EC2 instance (`t3.large`, 8 GB RAM, 30 GB `gp3` EBS).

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
- **Option B (On-host Let's Encrypt / Certbot or self-signed)**: Point a domain A record to the EC2 Elastic IP, obtain certificates in `deploy/nginx/certs/`, and add a `listen 443 ssl;` server block in `deploy/nginx/nginx.conf` redirecting `:80` to HTTPS. For IP-only HTTP testing before attaching a domain, temporarily set `COOKIE_SECURE=false` in `.env.prod` and restore `COOKIE_SECURE=true` as soon as TLS is enabled.

## 5. Local vs EC2 Verification Checklist

- **Verified locally (Windows, no Docker/Tesseract daemon)**:
  - Unit, auth/RBAC, permission matrix, audit hash-chain & SQLite immutability trigger, idempotency, cursor pagination, SQLite Alembic round-trip, deterministic routing table, interrupt/resume skipping OCR, parallel barrier & degraded `AgentFailure` fallback, async SSE replay (`Last-Event-ID`), redacted `/trace`, worker crash recovery, and Zod JSON Schema contract tests.
- **Must verify on GitHub Actions & EC2 host**:
  - `alembic upgrade/downgrade/upgrade` + `audit_events` immutability triggers + cross-instance `PostgresSaver` interrupt/resume against real `postgres:16-alpine` (configured in `.github/workflows/backend.yml`).
  - `docker compose --env-file .env.prod up -d --build` image build, container healthchecks, nginx SSE streaming (`proxy_buffering off` on `/stream`), S3 IAM role upload/download, and memory usage under load on `t3.large`.
