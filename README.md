# MEMORA Unified Intelligence Platform

Enterprise-grade, privacy-preserving organizational intelligence platform combining **FastAPI**, **Interactive Knowledge Graph (2D/3D Force Graph)**, **Hybrid Reciprocal Rank Retrieval (FAISS + BM25)**, **Low-Latency Streaming Grounded RAG (Groq LPU)**, and **True Multi-Tenant Isolation**.

> **Safety Guarantee:** Original baseline folders (`Riddhita KG memora/` and `purvaja Memora/`) remain 100% preserved and untouched.

---

## Final Mega-Project Documentation Suite (Phase 9)

- 📘 **[Final Technical Project Report](./docs/FINAL_TECHNICAL_PROJECT_REPORT.md)**: Complete academic and technical report including Abstract, Problem Statement, Literature Survey, Architecture, UML, ER, DFD, Module Implementations, Research Benchmark Tables, Testing & Verification.
- 📊 **[Presentation Slide Deck](./docs/PRESENTATION_SLIDES.md)**: 20 comprehensive defense slides with visual layouts, architectural diagrams, empirical comparison tables, and full speaker notes.
- 🎬 **[Live Demonstration Script](./docs/LIVE_DEMONSTRATION_SCRIPT.md)**: Step-by-step walkthrough for faculty and committee review, covering persona setups, grounded streaming queries, abstention tests, deduplicated uploads, and multi-tenant security attacks.
- 🚀 **[Deployment & Rollback Runbook](./DEPLOYMENT_AND_ROLLBACK.md)**: Staging operations runbook, Docker Compose commands, persistent volume specifications, Nginx reverse proxy configuration, health probes, hot SQLite WAL backups, and emergency rollback procedures.

---

## Key Achievements & Benchmarks

| Feature / Dimension | Verified Benchmark Metric |
|---|---|
| **End-to-End Latency** | **3.18 seconds** (down from 27.13s) with **312 ms TTFT** via Server-Sent Events |
| **Controlled KG Expansion** | **1,431 salient entities**, **1,753 relationships** with **100.00% evidence provenance** |
| **Retrieval Quality** | **0.8486 MRR** (+5.17%), **0.7917 Precision@1** (+11.77% gain over curated baseline) |
| **Abstention Accuracy** | **100.0%** zero-hallucination abstention on unanswerable queries |
| **Answerability Accuracy**| **100.0%** classification accuracy across evaluation dataset |
| **Backend Test Suite** | **143 / 143 passed (100%)** across 17 test modules |
| **Frontend Test Suite** | **22 / 22 passed (100%)** with **0 ESLint errors** and **clean production build** |
| **Multi-Tenant Security** | Defense-in-depth isolation enforced across Database, Retrieval, KG, and Cache tiers |

---

## Quick Start (Local Development)

### 1. Backend Server (Python 3.11 + FastAPI)

```powershell
cd backend
cp .env.example .env
# Populate MEMORA_SECRET_KEY, GROQ_API_KEY in backend/.env

.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Run complete backend test suite:
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest tests -q
```

### 2. Frontend Application (React 19 + Vite + Tailwind)

```powershell
cd frontend
cp .env.example .env
npm install
npm run dev
```

Run frontend tests, linter, and production build:
```powershell
cd frontend
npm test -- --run
npm run lint
npm run build
```

---

## Production & Staging Containerization (Phase 9)

MEMORA includes standardized Docker and Nginx configurations:

- `docker-compose.yml`: Multi-container composition with persistent volumes (`memora_instance_data`, `memora_corpus_data`, `memora_models_data`).
- `backend/Dockerfile`: Multi-stage Python 3.11 runtime running as unprivileged user `memora` (UID 10001).
- `frontend/Dockerfile`: Multi-stage Node.js builder + Nginx Alpine runner with SPA fallback.
- `nginx/nginx.conf` & `nginx/conf.d/default.conf`: Unbuffered reverse proxy for SSE streaming (`/ask/stream`) and HTTP security headers.
- `.env.staging.example`: Staging environment template.

To deploy on a host with Docker installed:
```bash
cp .env.staging.example .env.staging
# Configure staging secrets in .env.staging
docker compose up -d --build
```


---

## Foundation: Graph & Reasoning Engine (Riddhita-17/MEMORA)

### Original Graph Engine Overview

An evidence-based knowledge graph and hybrid retrieval component developed as part of the MEMORA project.

## My Contribution

Graph retrieval, hybrid retrieval, evidence verification, and reasoning.

## Modules

- Entity Extraction
- Entity Validation
- Relationship Extraction
- Relationship Validation
- Graph Ready Data
- Neo4j Import
- Graph Retrieval
- Hybrid Retrieval
- Experts Module

## Technology Stack

- Python
- Neo4j
- FAISS
- Sentence Transformers
- Hugging Face Transformers
- PyTorch
- Pandas
- NumPy
- Scikit-learn

## Setup

Install dependencies:

    pip install -r requirements.txt

Configure Neo4j and set the NEO4J_PASSWORD environment variable.

## Testing

    python run_regression_tests.py

    python -m reasoning.experts

## Development Status

Hybrid retrieval and Experts module implemented.
Decisions and Risks modules planned.

## Security

Never commit credentials, API keys, private datasets, or database backups.
