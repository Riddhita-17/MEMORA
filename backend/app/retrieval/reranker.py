"""Cross-Encoder reranker with graceful fallback when local weights are unavailable."""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def _load_cross_encoder(model_name: str, *, allow_download: bool) -> tuple[Any | None, str | None]:
    """Load CrossEncoder locally first without forcing large network downloads."""
    import os

    try:
        import torch
        torch.set_num_threads(1)
        if hasattr(torch, "set_num_interop_threads"):
            try:
                torch.set_num_interop_threads(1)
            except RuntimeError:
                pass
    except Exception:
        pass

    from sentence_transformers import CrossEncoder

    cache_folder = os.getenv("SENTENCE_TRANSFORMERS_HOME") or os.getenv("HF_HOME")

    try:
        model = CrossEncoder(model_name, cache_folder=cache_folder, device="cpu", local_files_only=True)
        return model, None
    except Exception as local_exc:
        if not allow_download:
            logger.warning(
                "Cross-Encoder '%s' not cached locally (local_files_only=True): %s. "
                "Using hybrid RRF order fallback.",
                model_name,
                local_exc,
            )
            return None, str(local_exc)

    try:
        model = CrossEncoder(model_name, cache_folder=cache_folder, device="cpu", local_files_only=False)
        return model, None
    except Exception as exc:
        logger.warning("Failed to load Cross-Encoder '%s': %s", model_name, exc)
        return None, str(exc)


class CrossEncoderReranker:
    """Re-ranks fused retrieval candidates or falls back gracefully."""

    def __init__(
        self,
        *,
        model: Any | None,
        model_name: str,
        init_error: str | None = None,
        allow_download: bool = False,
    ) -> None:
        self._model = model
        self.model_name = model_name
        self.init_error = init_error
        self.allow_download = allow_download
        import threading
        self._model_lock = threading.Lock()

    @property
    def model(self) -> Any | None:
        """Return CrossEncoder instance, lazy-loading on first access if needed."""
        if self._model is not None:
            return self._model
        with self._model_lock:
            if self._model is not None:
                return self._model
            if self.init_error or not self.model_name:
                return None
            logger.info("Lazy-loading CrossEncoder reranker model: %s (CPU)", self.model_name)
            loaded, err = _load_cross_encoder(
                self.model_name,
                allow_download=self.allow_download,
            )
            if err:
                self.init_error = f"Cross-Encoder unavailable: {err}"
                logger.warning(
                    "Cross-Encoder lazy-load failed, using hybrid RRF order fallback: %s",
                    err,
                )
                return None
            self._model = loaded
            return self._model

    @model.setter
    def model(self, value: Any | None) -> None:
        self._model = value

    @classmethod
    def from_config(
        cls,
        *,
        model_name: str,
        allow_download: bool = False,
        model: Any | None = None,
    ) -> "CrossEncoderReranker":
        """Create reranker instance from injected model or prepare for lazy loading."""
        if model is not None:
            return cls(model=model, model_name=model_name, init_error=None, allow_download=allow_download)

        # Defer loading until first rerank() invocation
        return cls(model=None, model_name=model_name, init_error=None, allow_download=allow_download)

    @property
    def available(self) -> bool:
        """Whether Cross-Encoder scoring is available or ready for lazy loading."""
        if self._model is not None:
            return True
        return self.init_error is None and bool(self.model_name)

    def diagnostics(self) -> dict[str, Any]:
        """Return safe reranker availability and fallback diagnostics."""
        return {
            "available": self.available,
            "model": self.model_name,
            "fallback_strategy": "hybrid_rrf_score_without_cross_encoder" if not self.available else None,
            "fallback_reason": self.init_error,
        }

    def rerank(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        *,
        top_k: int = 10,
        enabled: bool = True,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Rerank candidates when enabled and available; otherwise preserve order."""
        if not candidates or top_k <= 0:
            return [], False

        working = [dict(item) for item in candidates]
        if not enabled or not self.available:
            for idx, item in enumerate(working[:top_k], start=1):
                item["rerank_score"] = None
                item["final_rank"] = idx
                item["reranked"] = False
            return working[:top_k], False

        model = self.model
        if model is None:
            for idx, item in enumerate(working[:top_k], start=1):
                item["rerank_score"] = None
                item["final_rank"] = idx
                item["reranked"] = False
            return working[:top_k], False

        pairs = [(query, str(item.get("content") or "")) for item in working]
        try:
            try:
                import torch
                with torch.inference_mode():
                    scores = model.predict(pairs, batch_size=16, show_progress_bar=False)
            except (ImportError, TypeError):
                scores = model.predict(pairs)
            for item, score in zip(working, scores):
                item["rerank_score"] = float(score)
                item["reranked"] = True

            working.sort(key=lambda item: float(item["rerank_score"]), reverse=True)
            for idx, item in enumerate(working[:top_k], start=1):
                item["final_rank"] = idx
            return working[:top_k], True
        except Exception as exc:
            logger.warning(
                "Cross-Encoder prediction failed, keeping hybrid RRF ranking: %s",
                exc,
            )
            for idx, item in enumerate(working[:top_k], start=1):
                item["rerank_score"] = None
                item["final_rank"] = idx
                item["reranked"] = False
            return working[:top_k], False
