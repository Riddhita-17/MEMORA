"""Lightweight pre-flight configuration validation CLI for MEMORA Unified.

Audits runtime environment variables, security constraints, path assets,
and production safety rules without importing or initializing heavy ML models
(sentence-transformers, torch, FAISS).
"""

from __future__ import annotations

import sys
from pathlib import Path

# Add backend directory to sys.path so 'app' is importable directly
_BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from app.config import check_config, load_settings


def main() -> int:
    try:
        settings = load_settings()
        res = check_config(settings)
        print("MEMORA Pre-Flight Configuration Audit: PASS")
        for key, val in res.items():
            print(f"  {key}: {val}")
        return 0
    except Exception as exc:
        print(f"MEMORA Pre-Flight Configuration Audit: FAIL -> {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
