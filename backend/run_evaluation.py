"""Convenience entry point for running the MEMORA Phase 8E Research Evaluation."""

import sys
from pathlib import Path

# Ensure backend root is on sys.path
backend_dir = Path(__file__).resolve().parent
if str(backend_dir) not in sys.path:
    sys.path.insert(0, str(backend_dir))

from evaluation.runner import main

if __name__ == "__main__":
    main()
