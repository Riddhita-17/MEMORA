# MEMORA – Engineering Setup & Operational Runbook

**Academic Submission Package** | Academic Year 2025–2026  
**Project:** MEMORA Unified Intelligence Platform  
**Target Audience:** Evaluating Committee, System Administrators, Technical Reviewers  

---

## 1. System Requirements & Hardware Specifications

### Minimum Recommended Hardware
- **Processor**: Intel Core i5 / AMD Ryzen 5 or higher (x86_64, 4+ physical cores)
- **Memory (RAM)**: 8 GB minimum (16 GB recommended for FAISS vector embeddings and caching)
- **Disk Storage**: 5 GB available SSD storage for corpus parquet files, FAISS vector index, and model caches
- **Operating System**: Linux (Ubuntu 22.04+), macOS (Apple Silicon / Intel), or Windows 10/11 (x64)

### Software Dependencies
- **Python**: Version 3.11 (3.11.0 to 3.11.11 recommended)
- **Node.js**: Version 20 LTS (>= 20.10.0) with npm (>= 10.0.0)
- **Containerization (Optional for Staging)**: Docker Engine (>= 24.0.0) and Docker Compose V2 (>= 2.20.0)

---

## 2. Directory Layout & Submission Contents

The `final_submission/` directory contains all required academic deliverables:

```
memora_unified/final_submission/
├── MEMORA_Final_Technical_Project_Report.docx   # Word Report (Academic formatting, diagrams, tables)
├── MEMORA_Final_Technical_Project_Report.pdf    # PDF Report (Publication-ready with running headers)
├── MEMORA_Final_Presentation_Defense.pptx       # Genuine Editable 20-Slide PowerPoint Deck + Notes
├── FINAL_TECHNICAL_PROJECT_REPORT.md            # Markdown version of full technical report
├── PRESENTATION_SLIDES.md                       # Markdown version of 20 slides & speaker notes
├── LIVE_DEMONSTRATION_SCRIPT.md                 # 15-minute live examination demonstration script
├── SETUP_AND_OPERATIONS_GUIDE.md                # This operational guide
└── diagrams/                                    # 300-DPI publication-grade architecture diagrams
    ├── 01_system_architecture.png
    ├── 02_data_flow_diagram_level0_level1.png
    ├── 03_uml_class_diagram.png
    ├── 04_entity_relationship_diagram.png
    ├── 05_latency_breakdown_timeline.png
    └── 07_retrieval_ablation_comparison_chart.png
```

---

## 3. Native Execution Setup (No Docker Required)

If Docker is not installed on the evaluation machine (as confirmed on this Windows host), launch the system using the native verified runtime:

### Step 1: Configure Backend Environment
Navigate to `memora_unified/backend/`:
```bash
cd backend
cp .env.example .env
```
Ensure `backend/.env` contains your runtime secrets:
```ini
MEMORA_ENV=development
MEMORA_SECRET_KEY=memora-super-secret-key-32-chars-minimum-prod-ready
GROQ_API_KEY=gsk_your_groq_api_key_here
GROQ_MODEL=qwen/qwen3.8-27b
```

### Step 2: Activate Virtual Environment & Launch Backend
```powershell
# Windows PowerShell
cd "memora_unified\backend"
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8000
```
*Expected Console Output:*
```
[INFO] Domain catalog ready docs=722 experts=40 decisions=37 risks=1178
[INFO] KG Expansion completed: raw=25553, salient=1439, new_entities=1431, overlap=8, rels=1763
[INFO] Uvicorn running on http://127.0.0.1:8000
```

### Step 3: Run Backend Test Suite
Verify that all 143 integration and retrieval tests pass:
```powershell
cd "memora_unified\backend"
.\.venv\Scripts\python.exe -m pytest tests -q
# Expected output: 143 passed in ~330s
```

### Step 4: Launch Frontend Development Server
Open a second terminal window:
```powershell
cd "memora_unified\frontend"
npm install
npm run dev
```
Navigate to: `http://localhost:5173/`

### Step 5: Run Frontend Tests & Linter
```powershell
cd "memora_unified\frontend"
npm test -- --run
npm run lint
npm run build
```

---

## 4. Containerized Staging Deployment Setup (Docker Hosts)

For servers or evaluation machines equipped with Docker Engine:

```bash
cd memora_unified
cp .env.staging.example .env.staging
# Edit .env.staging with your staging keys

# Single-command build and background startup
docker compose -f docker-compose.yml up -d --build

# Check status of containers
docker compose ps

# Tail backend logs
docker compose logs -f backend
```

---

## 5. Health Checks & Verification Probes

Execute the following automated health checks against the running server (`http://127.0.0.1:8000` or `http://localhost` if behind Nginx):

```bash
# 1. Platform Health Check
curl -s http://127.0.0.1:8000/health | python -m json.tool

# Expected JSON response:
# {
#     "status": "ok",
#     "service": "MEMORA Unified",
#     "required_assets_ready": true,
#     "retrieval_initialized": true,
#     "rag_initialized": true
# }

# 2. Curated Knowledge Graph Overview
curl -s http://127.0.0.1:8000/graph/overview | python -m json.tool

# 3. Expanded Knowledge Graph Overview
curl -s "http://127.0.0.1:8000/graph/overview?include_expanded=true" | python -m json.tool
```

---

## 6. Zero-Downtime SQLite Backup Procedure

MEMORA uses SQLite with Write-Ahead Logging (`WAL` mode). Execute a safe, hot online backup without stopping the running application:

```bash
# From memora_unified/backend:
python -c "
import sqlite3
source = sqlite3.connect('instance/memora_accounts.db')
dest = sqlite3.connect('instance/memora_accounts_hot_backup.db')
with dest:
    source.backup(dest)
source.close()
dest.close()
print('Hot backup created successfully.')
"

# Verify backup integrity:
python -c "
import sqlite3
con = sqlite3.connect('instance/memora_accounts_hot_backup.db')
print('Integrity check:', con.execute('PRAGMA integrity_check').fetchall())
"
# Expected output: Integrity check: [('ok',)]
```

---

## 7. Audit Compliance & External Limitations Note

- **Host Environment Audit**: Evaluated on Windows 11 Build 26100 (x86_64).
- **Docker Daemon Status & Blocker**: Docker Desktop, Docker Engine, and Windows Subsystem for Linux (WSL) are **not installed** on this evaluation host. Per academic evaluation safety rules, no unauthorized software was installed. **Docker runtime container validation remains pending** until an environment equipped with Docker Engine is provisioned.
- **Staging Asset Validation**: All container assets (`docker-compose.yml`, `backend/Dockerfile`, `frontend/Dockerfile`, `nginx/nginx.conf`) have been thoroughly linted and statically validated.
- **Native Runtime Fully Operational**: Native local execution (FastAPI backend + Vite frontend) is 100% operational, verified, and passes 143/143 backend regression tests and 22/22 frontend tests.
- **Baseline Preservation**: Reference baseline folders `Riddhita KG memora/` and `purvaja Memora/` are completely preserved and untouched.

---

## 8. Pre-Seeded Verified Test Accounts (Synthetic Credentials)

For instant local evaluation, the SQLite database (`backend/instance/memora_accounts.db`) is pre-seeded with isolated synthetic test accounts:

| Persona | Organization / Company | Login Email | Role | Password |
|---|---|---|---|---|
| **Alice Graph** | Graph Test Company A (ID: 5) | `alice@graphtesta.com` | ADMIN | `SecurePass123!` |
| **Bob Graph** | Graph Test Company B (ID: 6) | `bob@graphtestb.com` | MEMBER | `SecurePass123!` |

*Self-Registration*: Reviewers may also click **Sign Up** on the login page (`http://localhost:5173/`) to create a brand-new company workspace with custom credentials.
