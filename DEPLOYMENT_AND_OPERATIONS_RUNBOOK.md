# MEMORA Production Deployment & Operations Runbook

This runbook provides complete operational procedures for deploying, configuring, monitoring, backing up, and troubleshooting the **MEMORA Unified Platform** in production environments.

---

## 1. System Architecture Overview

```
                      Internet / Client Traffic
                                  │
                                  ▼
                   ┌─────────────────────────────┐
                   │   Nginx (Port 80 / 443)     │
                   │   - TLS Termination         │
                   │   - SPA Static Fallback     │
                   │   - Gzip Asset Compression  │
                   │   - X-Request-ID Injection  │
                   └──────────────┬──────────────┘
                                  │
                 ┌────────────────┴────────────────┐
                 │                                 │
                 ▼                                 ▼
         / (Frontend SPA)                 /api/ (Reverse Proxy)
   ┌───────────────────────────┐      ┌─────────────────────────────┐
   │ Vite Static Files         │      │ FastAPI Application (Uvicorn)│
   │ - index.html (no-cache)   │      │ - Port 8000                 │
   │ - /assets/ (immutable)    │      │ - Non-root user (UID 10001) │
   └───────────────────────────┘      └──────────────┬──────────────┘
                                                     │
                 ┌───────────────────┬───────────────┴───────────────┐
                 │                   │                               │
                 ▼                   ▼                               ▼
      ┌─────────────────────┐ ┌─────────────┐             ┌────────────────────┐
      │ SQLite 3 (WAL mode) │ │ Redis (opt) │             │ External Services  │
      │ - busy_timeout=5000 │ │ - Multi-    │             │ - Groq Cloud API   │
      │ - persistent volume │ │   worker    │             │ - Neo4j KG (opt)   │
      │ - hot online backup │ │   rate      │             │ - SMTP Provider    │
      └─────────────────────┘ │   limiting  │             └────────────────────┘
                              └─────────────┘
```

---

## 2. Environment Variables & Secret Management

All production settings are configured via environment variables. **Never commit `.env` files or hardcode secrets into images.**

### Core Platform Settings
| Variable | Description | Example / Allowed Values | Default |
| :--- | :--- | :--- | :--- |
| `MEMORA_ENV` | Application environment | `production` / `development` | `development` |
| `MEMORA_SECRET_KEY` | Session & CSRF HMAC signing key | Must be $\ge 32$ random characters | *(none; fails fast in prod)* |
| `MEMORA_SESSION_COOKIE_SECURE` | Enforce Secure flag on cookies | `true` in production | `true` when `MEMORA_ENV=production` |
| `MEMORA_FRONTEND_BASE_URL` | Canonical frontend domain | `https://app.memora.example` | `http://localhost:5173` |
| `MEMORA_CORS_ORIGINS` | Allowed CORS origins | `https://app.memora.example` | Localhost origins |

### Authentication & Account Security
| Variable | Description | Example / Allowed Values | Default |
| :--- | :--- | :--- | :--- |
| `MEMORA_LOGIN_MAX_ATTEMPTS` | Failed login attempt threshold | Integer (e.g. `5`) | `5` |
| `MEMORA_LOGIN_WINDOW_SECONDS`| Sliding failure window | Integer seconds | `300` (5m) |
| `MEMORA_LOGIN_COOLDOWN_SECONDS`| Lockout duration | Integer seconds | `60` (1m) |
| `MEMORA_REQUIRE_EMAIL_VERIFICATION` | Block unverified logins | `true` / `false` | `true` |
| `MEMORA_INVITE_TTL_HOURS` | Team invitation expiry | Integer hours | `72` |
| `MEMORA_EMAIL_VERIFY_TTL_HOURS` | Email verification expiry | Integer hours | `24` |
| `MEMORA_PASSWORD_RESET_TTL_MINUTES` | Password reset expiry | Integer minutes | `30` |

### Email & SMTP Delivery
| Variable | Description | Example / Allowed Values | Default |
| :--- | :--- | :--- | :--- |
| `MEMORA_EMAIL_MODE` | Email provider backend | `smtp` (required in prod) or `dev_outbox` | `dev_outbox` |
| `MEMORA_EMAIL_FROM` | Sender address | `no-reply@memora.example` | `no-reply@memora.local` |
| `MEMORA_SMTP_HOST` | Outgoing SMTP mail server | `smtp.sendgrid.net`, `email-smtp.us-east-1.amazonaws.com` | *(none; fails fast in prod)* |
| `MEMORA_SMTP_PORT` | SMTP port | `587` (STARTTLS) or `465` (SSL) | `587` |
| `MEMORA_SMTP_USERNAME` | SMTP authentication username | `apikey` | *(optional)* |
| `MEMORA_SMTP_PASSWORD` | SMTP authentication password | `your-smtp-api-key` | *(optional)* |
| `MEMORA_SMTP_USE_TLS` | Upgrade plain socket via STARTTLS | `true` / `false` | `true` |
| `MEMORA_SMTP_USE_SSL` | Direct SSL/TLS wrapper | `true` / `false` (auto for port 465) | `false` |

### Logging, Rate Limiting & Reverse Proxy
| Variable | Description | Example / Allowed Values | Default |
| :--- | :--- | :--- | :--- |
| `MEMORA_LOG_FORMAT` | Log format | `json` (structured) or `text` | `json` in prod |
| `MEMORA_TRUSTED_PROXIES` | Trusted reverse proxy IPs / CIDRs | `127.0.0.1,::1,10.0.0.0/8,frontend` | `127.0.0.1,::1` |
| `MEMORA_RATE_LIMIT_BACKEND` | Storage backend for rate limiters | `in_memory` (single-worker) or `redis` | `in_memory` |
| `MEMORA_REDIS_URL` | Redis connection URL | `redis://redis:6379/0` | `redis://localhost:6379/0` |
| `MEMORA_RATE_LIMIT_MAX_BUCKETS` | Max in-memory tracking buckets | Integer (e.g. `10000`) | `10000` |

### AI & Knowledge Graph Integration
| Variable | Description | Example / Allowed Values | Default |
| :--- | :--- | :--- | :--- |
| `GROQ_API_KEY` | Groq Cloud LLM API key | `gsk_...` | *(empty; fallback enabled)* |
| `GROQ_MODEL` | Groq model identifier | `qwen/qwen3.8-27b` | `qwen/qwen3.8-27b` |
| `NEO4J_URI` | Neo4j cluster / bolt URI | `neo4j://neo4j:7687` | `neo4j://127.0.0.1:7687` |
| `NEO4J_USER` | Neo4j username | `neo4j` | `neo4j` |
| `NEO4J_PASSWORD` | Neo4j password | *(secret)* | *(empty; fallback enabled)* |

---

## 3. Reverse Proxy & HTTPS Configuration

The production Nginx template is located at `deploy/nginx/memora.conf`.

### Key Responsibilities:
1. **SPA Deep-Route Fallback**: Handles HTML5 client routing (`try_files $uri $uri/ /index.html;`) so direct browser refreshes on `/decisions`, `/experts`, `/risks`, `/settings`, `/verify-email`, and `/reset-password` work seamlessly.
2. **Path Rewriting**: Automatically strips `/api/` prefix and forwards traffic to the FastAPI backend upstream (`http://backend:8000`).
3. **Request ID Propagation**: If an incoming client or upstream load balancer provides `X-Request-ID`, Nginx preserves it; otherwise, Nginx generates a unique `$request_id` and forwards it via `proxy_set_header X-Request-ID $req_id;`.
4. **Proxy Headers**: Passes `X-Real-IP`, `X-Forwarded-For`, and `X-Forwarded-Proto`. The FastAPI backend matches `request.client.host` against `MEMORA_TRUSTED_PROXIES` before trusting `X-Forwarded-For`.

---

## 4. Multi-Worker & Redis Setup

### Single-Worker Deployments (Default)
For standard deployments running a single Uvicorn worker per container:
- Set `MEMORA_RATE_LIMIT_BACKEND=in_memory`.
- In-memory buckets are thread-safe and bounded by `MEMORA_RATE_LIMIT_MAX_BUCKETS=10000`.
- Memory is continually pruned via `cleanup_expired()`.

### Multi-Worker Deployments
For horizontal scaling (multiple Uvicorn workers or multi-instance containers):
- Set `MEMORA_RATE_LIMIT_BACKEND=redis`.
- Set `MEMORA_REDIS_URL=redis://redis:6379/0`.
- Ensure the `redis` Python package is installed (`pip install redis>=5.0.0`).
- **Failsafe**: If Redis is configured but unreachable on startup, the application raises `RuntimeError` immediately, preventing silent fallback to process-local rate limiting.

---

## 5. Persistent Storage & Volume Requirements

The application container uses three persistent mount points:
1. `/app/instance`: Contains the SQLite accounts database (`memora_accounts.db`), WAL journal, and backups directory (`/app/instance/backups`). Must be mounted to a durable persistent volume (`memora_sqlite_data`).
2. `/app/models`: Contains the FAISS index (`MEMORA_faiss.index`) and embeddings (`MEMORA_embeddings.npy`). Must be mounted to `memora_model_data`.
3. `/app/data`: Contains the parquet documents and graph CSV datasets. Must be mounted to `memora_corpus_data`.

---

## 6. Zero-Downtime Backup & Restore Procedures

### Creating an Online Hot Backup
To create a consistent, non-blocking snapshot using the SQLite online backup API:
```bash
# Inside container or host environment
python backend/scripts/backup_db.py backup
```
- Outputs hot backup file: `backend/instance/backups/memora_accounts_YYYYMMDDTHHMMSSZ.db`.
- Computes SHA-256 checksum and saves sidecar `.sha256` file.
- Performs immediate `PRAGMA integrity_check` on the backup file.

### Verifying a Backup
```bash
python backend/scripts/backup_db.py verify "backend/instance/backups/memora_accounts_YYYYMMDDTHHMMSSZ.db"
```

### Safe Restore Procedure
> [!CAUTION]
> Never overwrite a live running database directly. Always test restore into an isolated verification target first.

1. **Test Restore into Verification Target**:
   ```python
   from pathlib import Path
   from backend.scripts.backup_db import restore_to_verification_target
   
   res = restore_to_verification_target(
       Path("backend/instance/backups/memora_accounts_20261113T092150Z.db"),
       Path("/tmp/verify_restore.db")
   )
   print(res["status"], res["table_counts"])
   ```
2. **Apply Live Restore (Maintenance Window)**:
   - Stop backend service (`docker compose stop backend`).
   - Copy verified backup over `instance/memora_accounts.db`.
   - Remove stale WAL / SHM files (`rm -f instance/memora_accounts.db-wal instance/memora_accounts.db-shm`).
   - Start backend service (`docker compose start backend`).
   - Verify health: `curl -f http://localhost:8000/health`.

---

## 7. Pre-Flight Configuration Audit & Health Checks

### Instant Pre-Flight Check CLI
Before starting or after updating configuration, run the pre-flight check CLI ($< 0.2$s execution):
```bash
python backend/scripts/check_config.py
```
Validates required production variables, secret strengths, database existence, SMTP host parameters, and data assets.

### Health Check Endpoints
- **Liveness & Readiness**: `GET /health`
  Returns HTTP 200 with JSON summary of database connectivity, vector index readiness, LLM provider state, and asset statuses. Zero secrets are exposed.
- **Root Banner**: `GET /`
  Returns HTTP 200 service banner without triggering heavy model loads.

---

## 8. Deployment & Rollback Procedures

### Standard Docker Compose Deployment
```bash
# 1. Populate production secrets in .env
# 2. Run pre-flight configuration check
docker compose run --rm backend python scripts/check_config.py

# 3. Build and launch containers
docker compose -f docker/docker-compose.prod.yml up -d --build

# 4. Verify healthy status
docker compose -f docker/docker-compose.prod.yml ps
curl -f http://localhost/api/health
```

### Rollback Procedure
If an issue occurs post-deployment:
1. Revert container image tags in `docker-compose.prod.yml` to the previous verified release.
2. If database schema was changed, restore the pre-deployment database backup following Section 6.
3. Restart services:
   ```bash
   docker compose -f docker/docker-compose.prod.yml up -d
   ```
4. Verify system health via `GET /health`.
