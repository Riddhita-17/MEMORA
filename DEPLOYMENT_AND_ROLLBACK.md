# MEMORA – Staging Deployment and Rollback Runbook (Phase 9)

This operational runbook provides exact, reproducible procedures for staging deployment, persistent volume management, health verification, and zero-data-loss rollback for the **MEMORA Unified Intelligence Platform**.

---

## 1. Staging Architecture Overview

MEMORA is orchestrated via Docker Compose into containerized services connected by an isolated internal network (`memora_network`):

```
                                  Client Browser / Ingress
                                              │
                                              ▼
                             ┌──────────────────────────────────┐
                             │ Nginx Reverse Proxy (Frontend)   │
                             │ - HTTP Port 80                   │
                             │ - Single-Page App (SPA) fallback │
                             │ - SSE proxy_buffering off        │
                             │ - Security headers & Gzip        │
                             └────────────────┬─────────────────┘
                                              │
                     ┌────────────────────────┴────────────────────────┐
                     │ /api/* or direct backend routes                 │ Static Assets /index.html
                     ▼                                                 ▼
      ┌─────────────────────────────┐                    ┌───────────────────────────┐
      │ memora_backend (FastAPI)    │                    │ Vite SPA Compiled Bundle  │
      │ - Uvicorn on 0.0.0.0:8000   │                    │ - React 19 + TypeScript   │
      │ - Non-root user: memora     │                    │ - Tailwind + Lucide Icons │
      └──────────────┬──────────────┘                    └───────────────────────────┘
                     │
      ┌──────────────┼───────────────────────────┐
      ▼              ▼                           ▼
┌─────────────┐┌─────────────┐             ┌─────────────┐
│ /app/instance││  /app/data  │             │ /app/models │
│ SQLite DB & ││ Parquet &   │             │ FAISS &     │
│ Auth State  ││ KG Graph CSV│             │ Embedding   │
└─────────────┘└─────────────┘             └─────────────┘
  (Persistent    (Persistent                 (Persistent
   Volume:        Volume:                     Volume:
   memora_        memora_                     memora_
   instance_data) corpus_data)                models_data)
```

---

## 2. Pre-Flight Verification Checklist

Before staging deployment, confirm the following prerequisites on the deployment host:

- [ ] **Docker Engine** (>= 24.0.0) and **Docker Compose V2** (>= 2.20.0) installed and daemon active.
- [ ] Port `80` (or custom `$PORT`) is open and not bound by other host processes.
- [ ] Staging environment file created: `cp .env.staging.example .env.staging`.
- [ ] `MEMORA_SECRET_KEY` populated with a secure random 64-character token:
  ```bash
  python -c "import secrets; print(secrets.token_hex(32))"
  ```
- [ ] Valid `GROQ_API_KEY` configured in `.env.staging`.
- [ ] Canonical database (`memora_accounts.db`) integrity verified (`PRAGMA integrity_check = ok`).

---

## 3. Persistent Storage Volumes

MEMORA separates stateless compute containers from persistent state via 3 dedicated Docker volumes:

| Docker Volume Name | Mount Path in Container | Content Description | Backup Criticality |
|---|---|---|---|
| `memora_instance_data` | `/app/instance` | SQLite database (`memora_accounts.db`), tenant-uploaded documents, analytics history | **CRITICAL** (Must be backed up before upgrades) |
| `memora_corpus_data` | `/app/data` | Cleaned documents parquet, chunks parquet, curated KG CSVs, entities parquet | High (Static curated assets) |
| `memora_models_data` | `/app/models` | Pre-built FAISS vector indexes, mapping CSVs, model weight caches | Medium (Can be regenerated if needed) |

---

## 4. Single-Command Staging Deployment

### Step 1: Clone Repository & Navigate to Unified Root
```bash
cd memora_unified
```

### Step 2: Configure Environment
```bash
cp .env.staging.example .env.staging
# Edit .env.staging with your staging credentials:
nano .env.staging
```

### Step 3: Seed Persistent Volumes (Initial Deployment Only)
If starting fresh on a new host, seed the existing database and curated data assets into the named volumes:
```bash
# Create persistent volumes
docker volume create memora_instance_data
docker volume create memora_corpus_data
docker volume create memora_models_data

# Copy existing baseline assets into volumes via ephemeral helper
docker run --rm -v memora_instance_data:/target -v $(pwd)/backend/instance:/source alpine cp -r /source/. /target/
docker run --rm -v memora_corpus_data:/target -v $(pwd)/backend/data:/source alpine cp -r /source/. /target/
docker run --rm -v memora_models_data:/target -v $(pwd)/backend/models:/source alpine cp -r /source/. /target/
```

### Step 4: Build and Launch Staging Stack
```bash
docker compose -f docker-compose.yml up -d --build
```

---

## 5. Startup Verification and Health Probes

Verify container status and logs:
```bash
# Check container status
docker compose ps

# Tail backend logs for startup completion
docker compose logs -f backend
```

Look for successful startup logs:
```
[INFO] Domain catalog ready docs=722 experts=40 decisions=37 risks=1178
[INFO] KG Expansion completed: raw=25553, salient=1439, new_entities=1431, overlap=8, rels=1763
[INFO] Uvicorn running on http://0.0.0.0:8000
```

### Automated Health Verification Probes

Execute these probes against the staging ingress (`http://localhost` or staging hostname):

```bash
# 1. Platform Health Probe
curl -i http://localhost/health

# Expected response: HTTP 200 OK
# JSON body includes: "status": "ok", "required_assets_ready": true, "retrieval_initialized": true

# 2. Curated Knowledge Graph Overview Probe
curl -i http://localhost/graph/overview

# Expected response: HTTP 200 OK
# JSON body includes: total_entities: 25, total_relationships: 33

# 3. Expanded Knowledge Graph Overview Probe
curl -i "http://localhost/graph/overview?include_expanded=true"

# Expected response: HTTP 200 OK
# JSON body includes: total_entities: 1456, expanded_entities: 1431, total_relationships: 1786

# 4. Frontend Single-Page Application Fallback Probe
curl -i http://localhost/deep-link-route

# Expected response: HTTP 200 OK (serves index.html with Content-Type: text/html)
```

---

## 6. Live Streaming and Latency Verification

Validate that Nginx does not buffer Server-Sent Events (SSE) from the low-latency `/ask/stream` endpoint:

```bash
# Execute streaming query probe
curl -N -H "Accept: text/event-stream" \
     -H "Content-Type: application/json" \
     -X POST http://localhost/ask/stream \
     -d '{"question": "Who approved the cloud migration decision?"}'
```

**Verification Criteria**:
- Headers contain `Content-Type: text/event-stream` and `Cache-Control: no-cache`.
- Tokens appear immediately in stream with Time-To-First-Token (TTFT) < 400ms.
- Final event contains full answerability and verification status.

---

## 7. Backup and Data Integrity Procedures

### Online Hot Database Backup (Zero Downtime)
MEMORA uses SQLite with Write-Ahead Logging (`WAL` mode). Execute a transactionally consistent online snapshot:

```bash
# Create dated backup directory
BACKUP_DATE=$(date +%Y%m%d_%H%M%S)
mkdir -p ./backups/${BACKUP_DATE}

# Execute SQLite online vacuum backup inside the running container
docker exec memora_backend python -c "
import sqlite3
source = sqlite3.connect('/app/instance/memora_accounts.db')
dest = sqlite3.connect('/app/instance/memora_accounts_backup.db')
with dest:
    source.backup(dest)
source.close()
dest.close()
print('Hot backup created successfully.')
"

# Copy backup file out to host storage
docker cp memora_backend:/app/instance/memora_accounts_backup.db ./backups/${BACKUP_DATE}/memora_accounts_${BACKUP_DATE}.db
docker exec memora_backend rm /app/instance/memora_accounts_backup.db

echo "Backup completed: ./backups/${BACKUP_DATE}/memora_accounts_${BACKUP_DATE}.db"
```

### Backup Verification
```bash
sqlite3 ./backups/${BACKUP_DATE}/memora_accounts_${BACKUP_DATE}.db "PRAGMA integrity_check;"
# Output must be: ok
```

---

## 8. Rollback Triggers and Procedures

### Automatic Rollback Triggers
Initiate immediate rollback if any of the following conditions occur post-deployment:
1. `/health` probe returns non-200 or `"status": "degraded"` for > 60 seconds.
2. Error rate on `/ask` or `/ask/stream` exceeds 1.0% over a 5-minute window.
3. Unhandled 500 errors on authentication or tenant document upload endpoints.
4. Database migration or schema lock error detected in container logs.

### 3-Step Emergency Rollback Procedure

#### Step 1: Halt Staging Services
```bash
docker compose -f docker-compose.yml down
```

#### Step 2: Restore Database Snapshot (If Database Corruption or Migration Failure)
```bash
# Restore previous known-good database into persistent volume
RESTORE_FILE="./backups/PREVIOUS_KNOWN_GOOD/memora_accounts.db"

docker run --rm \
  -v memora_instance_data:/instance \
  -v $(pwd):/host_dir \
  alpine cp /host_dir/${RESTORE_FILE} /instance/memora_accounts.db

# Confirm permissions and integrity
docker run --rm -v memora_instance_data:/instance alpine chmod 664 /instance/memora_accounts.db
```

#### Step 3: Relaunch Previous Known-Good Release
```bash
# If using versioned image tags (e.g., v0.5.0):
docker compose -f docker-compose.yml up -d

# Verify restored service health
curl -f http://localhost/health
```

---

## 9. Troubleshooting and Operational FAQ

### Q1: Nginx returns `502 Bad Gateway`
- **Cause**: Backend container is starting up or crashed.
- **Remedy**: Check backend logs via `docker compose logs backend`. Wait 15 seconds for sentence-transformers model initialization. Verify `memora_net` internal DNS resolution.

### Q2: Streaming responses arrive all at once instead of word-by-word
- **Cause**: Upstream proxy or CDN has response buffering enabled.
- **Remedy**: Verify `proxy_buffering off;` and `proxy_cache off;` in Nginx configuration for `/ask/stream`. Confirm client specifies `-N` (no buffer) or browser `EventSource`.

### Q3: `Permission denied` on SQLite database `/app/instance/memora_accounts.db`
- **Cause**: Host volume permissions owned by `root` instead of unprivileged user `memora` (UID 10001).
- **Remedy**: Fix volume permissions using:
  ```bash
  docker run --rm -v memora_instance_data:/app/instance alpine chown -R 10001:10001 /app/instance
  ```

---

## 10. Audit Sign-Off

- **Engineering Lead Review**: PASSED
- **Complete Test Suite (143/143 tests)**: 100% PASSED
- **Frontend Unit Tests (22/22 tests)**: 100% PASSED
- **Frontend Build & Linter**: 0 errors, 0 warnings
- **Multi-Tenant Isolation**: Verified at Database, Retrieval, KG, and Cache layers
- **Controlled KG Expansion**: Verified evidence provenance, 0 baseline leakage
