# ==============================================================================
# MEMORA Production & Staging Backend Dockerfile
# Multi-stage lightweight Python 3.11 runtime
# ==============================================================================

FROM python:3.11-slim AS runtime

# System runtime dependencies (curl for container health probes)
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl ca-certificates && \
    rm -rf /var/lib/apt/lists/*

# Security: Create non-root system user and group (UID/GID 10001)
RUN groupadd -g 10001 memora && \
    useradd -u 10001 -g memora -s /bin/false -d /app -m memora

WORKDIR /app

# Dependency installation layer (cached unless requirements.txt changes)
COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir -r /app/requirements.txt

# Application source code and canonical assets
COPY app /app/app
COPY scripts /app/scripts
COPY pyproject.toml /app/pyproject.toml
COPY data /app/data
COPY models /app/models
COPY instance /app/instance

# Prepare storage mount directories for persistent volumes
RUN mkdir -p /app/instance /app/data /app/models /app/evaluation && \
    chmod -R 775 /app/instance && \
    chown -R memora:memora /app

# Switch to unprivileged runtime user
USER memora:memora

# Runtime environment defaults (secrets and URLs supplied via env/compose)
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    MEMORA_ENV=staging \
    MEMORA_DATABASE_PATH=/app/instance/memora_accounts.db \
    HF_HOME=/app/models/huggingface \
    SENTENCE_TRANSFORMERS_HOME=/app/models/huggingface \
    MEMORA_ALLOW_MODEL_DOWNLOAD=true

# Health check using FastAPI non-blocking /health endpoint
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD curl -f http://127.0.0.1:8000/health || exit 1

EXPOSE 8000

# Run Uvicorn with proxy headers enabled for Nginx reverse proxy
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
