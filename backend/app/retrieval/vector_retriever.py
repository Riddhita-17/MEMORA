"""FAISS dense vector retriever backed by MEMORA index, mapping CSV, and chunks."""

from __future__ import annotations

from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
import threading
from typing import Any

import faiss
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)
# Run all SentenceTransformer encodes on one persistent OS thread so PyTorch/OpenMP
# never re-initializes per-thread worker pools across FastAPI/AnyIO worker threads.
_EMBED_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="memora-embed")


def _load_sentence_transformer(model_name: str, *, allow_download: bool) -> tuple[Any | None, str | None]:
    """Load SentenceTransformer from local cache first without unnecessary downloads."""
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

    from sentence_transformers import SentenceTransformer

    cache_folder = os.getenv("SENTENCE_TRANSFORMERS_HOME") or os.getenv("HF_HOME")

    try:
        model = SentenceTransformer(model_name, cache_folder=cache_folder, device="cpu", local_files_only=True)
        return model, None
    except Exception as local_exc:
        if not allow_download:
            logger.warning(
                "Embedding model '%s' not available locally (local_files_only=True): %s",
                model_name,
                local_exc,
            )
            return None, str(local_exc)

    try:
        model = SentenceTransformer(model_name, cache_folder=cache_folder, device="cpu", local_files_only=False)
        return model, None
    except Exception as exc:
        logger.warning("Failed to load embedding model '%s': %s", model_name, exc)
        return None, str(exc)


class FaissVectorRetriever:
    """Thread-safe lifecycle wrapper around FAISS index, mapping, and bi-encoder."""

    def __init__(
        self,
        *,
        faiss_index: faiss.Index | None,
        index_to_chunk_row: dict[int, int],
        chunks_df: pd.DataFrame,
        embedding_model: Any | None,
        model_name: str,
        init_error: str | None = None,
        allow_download: bool = False,
    ) -> None:
        self.faiss_index = faiss_index
        self.index_to_chunk_row = index_to_chunk_row
        self.chunks_df = chunks_df
        self._embedding_model = embedding_model
        self.model_name = model_name
        self.init_error = init_error
        self.allow_download = allow_download
        self._model_lock = threading.Lock()
        self._encode_lock = threading.Lock()
        self._query_vec_cache: OrderedDict[str, np.ndarray] = OrderedDict()
        self._query_vec_cache_max = 1024
        self._chunk_records: list[dict[str, Any]] = (
            [
                {
                    "chunk_id": str(rec.get("chunk_id") or ""),
                    "doc_id": str(rec.get("doc_id") or ""),
                    "company_id": rec.get("company_id"),
                    "is_active": bool(rec.get("is_active", True)),
                    "source_type": str(rec.get("source_type") or ""),
                    "title": str(rec.get("title") or ""),
                    "chunk_index": int(rec.get("chunk_index") or 0),
                    "content": str(rec.get("content") or ""),
                }
                for rec in chunks_df.to_dict("records")
            ]
            if not chunks_df.empty
            else []
        )

    @property
    def embedding_model(self) -> Any | None:
        """Return SentenceTransformer instance, lazy-loading on first access if needed."""
        if self._embedding_model is not None:
            return self._embedding_model
        with self._model_lock:
            if self._embedding_model is not None:
                return self._embedding_model
            if self.init_error or self.faiss_index is None:
                return None
            logger.info("Lazy-loading SentenceTransformer embedding model: %s (CPU)", self.model_name)
            model, err = _load_sentence_transformer(
                self.model_name,
                allow_download=self.allow_download,
            )
            if err:
                self.init_error = f"Embedding model unavailable: {err}"
                logger.warning("Failed lazy-loading embedding model: %s", err)
                return None
            dim_getter = getattr(model, "get_embedding_dimension", None)
            if dim_getter is None:
                dim_getter = getattr(model, "get_sentence_embedding_dimension", None)
            model_dim = dim_getter() if callable(dim_getter) else None
            if model_dim is not None and self.faiss_index is not None and int(model_dim) != int(self.faiss_index.d):
                self.init_error = f"Dimension mismatch: FAISS d={self.faiss_index.d} vs model dim={model_dim}"
                logger.error("%s", self.init_error)
                return None
            self._embedding_model = model
            return self._embedding_model

    @embedding_model.setter
    def embedding_model(self, model: Any | None) -> None:
        self._embedding_model = model

    @classmethod
    def from_paths(
        cls,
        *,
        index_path: Path,
        mapping_path: Path,
        chunks_df: pd.DataFrame,
        model_name: str,
        allow_download: bool = False,
        embedding_model: Any | None = None,
    ) -> "FaissVectorRetriever":
        """Load FAISS index and mapping CSV safely, preparing embedding model for lazy loading."""
        errors: list[str] = []
        faiss_index: faiss.Index | None = None
        index_to_chunk_row: dict[int, int] = {}

        if not index_path.is_file():
            errors.append(f"Missing FAISS index at {index_path.name}")
        elif not mapping_path.is_file():
            errors.append(f"Missing FAISS mapping CSV at {mapping_path.name}")
        elif chunks_df.empty:
            errors.append("Chunks dataframe is empty")
        else:
            try:
                faiss_index = faiss.read_index(str(index_path))
                mapping_df = pd.read_csv(mapping_path)
                if not {"faiss_index", "chunk_dataframe_index"}.issubset(mapping_df.columns):
                    raise ValueError(
                        "MEMORA_faiss_mapping.csv must contain faiss_index and chunk_dataframe_index."
                    )
                index_to_chunk_row = {
                    int(row.faiss_index): int(row.chunk_dataframe_index)
                    for row in mapping_df.itertuples(index=False)
                }
            except Exception as exc:
                logger.warning("Failed loading FAISS artifacts: %s", exc)
                faiss_index = None
                index_to_chunk_row = {}
                errors.append(str(exc))

        loaded_model = embedding_model
        # If an explicit model was injected (e.g. test fake encoder), check dimension immediately
        if faiss_index is not None and loaded_model is not None:
            dim_getter = getattr(loaded_model, "get_embedding_dimension", None)
            if dim_getter is None:
                dim_getter = getattr(loaded_model, "get_sentence_embedding_dimension", None)
            model_dim = dim_getter() if callable(dim_getter) else None
            if model_dim is not None and int(model_dim) != int(faiss_index.d):
                errors.append(
                    f"Dimension mismatch: FAISS d={faiss_index.d} vs model dim={model_dim}"
                )
                faiss_index = None

        retriever = cls(
            faiss_index=faiss_index,
            index_to_chunk_row=index_to_chunk_row,
            chunks_df=chunks_df,
            embedding_model=loaded_model,
            model_name=model_name,
            init_error="; ".join(errors) if errors else None,
            allow_download=allow_download,
        )
        return retriever

    @property
    def index_loaded(self) -> bool:
        """Whether the FAISS index and mapping are loaded."""
        return self.faiss_index is not None and bool(self.index_to_chunk_row)

    @property
    def embedding_available(self) -> bool:
        """Whether the query embedding model is loaded or ready for lazy loading."""
        if self._embedding_model is not None:
            return True
        return self.init_error is None and self.index_loaded

    @property
    def available(self) -> bool:
        """Whether vector search can execute live queries."""
        return self.index_loaded and self.embedding_available and not self.chunks_df.empty

    def diagnostics(self) -> dict[str, Any]:
        """Return safe diagnostics describing index size, dimensions, and availability."""
        return {
            "available": self.available,
            "index_loaded": self.index_loaded,
            "embedding_model_available": self.embedding_available,
            "embedding_model": self.model_name,
            "ntotal": int(self.faiss_index.ntotal) if self.faiss_index is not None else 0,
            "dimension": int(self.faiss_index.d) if self.faiss_index is not None else 0,
            "mapping_entries": len(self.index_to_chunk_row),
            "fallback_reason": self.init_error,
        }

    def _encode_uncached(self, text: str) -> np.ndarray:
        model = self.embedding_model
        if model is None:
            raise RuntimeError(f"Embedding model '{self.model_name}' could not be loaded: {self.init_error}")

        try:
            import torch
            with torch.inference_mode():
                try:
                    query_vec = model.encode(
                        [text],
                        convert_to_numpy=True,
                        normalize_embeddings=True,
                        show_progress_bar=False,
                        batch_size=16,
                    )
                except TypeError:
                    query_vec = model.encode(
                        [text],
                        convert_to_numpy=True,
                        normalize_embeddings=True,
                    )
        except ImportError:
            try:
                query_vec = model.encode(
                    [text],
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                    show_progress_bar=False,
                    batch_size=16,
                )
            except TypeError:
                query_vec = model.encode(
                    [text],
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                )
        query_arr = np.asarray(query_vec, dtype="float32")
        if query_arr.ndim == 1:
            query_arr = query_arr.reshape(1, -1)
        return query_arr

    def add_chunks(
        self,
        new_chunks: list[dict[str, Any]],
        embeddings: np.ndarray,
    ) -> None:
        """Add new chunk embeddings and metadata dynamically to the FAISS index."""
        if not new_chunks or self.faiss_index is None:
            return
        emb_arr = np.asarray(embeddings, dtype="float32")
        if emb_arr.ndim == 1:
            emb_arr = emb_arr.reshape(1, -1)
        faiss.normalize_L2(emb_arr)

        start_faiss_idx = int(self.faiss_index.ntotal)
        self.faiss_index.add(emb_arr)

        for offset, chunk in enumerate(new_chunks):
            current_faiss_idx = start_faiss_idx + offset
            chunk_row_idx = len(self._chunk_records)
            self._chunk_records.append(
                {
                    "chunk_id": str(chunk.get("chunk_id") or ""),
                    "doc_id": str(chunk.get("doc_id") or ""),
                    "company_id": chunk.get("company_id"),
                    "is_active": bool(chunk.get("is_active", True)),
                    "source_type": str(chunk.get("source_type") or "upload"),
                    "title": str(chunk.get("title") or ""),
                    "chunk_index": int(chunk.get("chunk_index") or 0),
                    "content": str(chunk.get("content") or ""),
                }
            )
            self.index_to_chunk_row[current_faiss_idx] = chunk_row_idx

    def deactivate_document(self, doc_id: str, *, company_id: int | str | None = None) -> int:
        """Deactivate all chunks belonging to doc_id so they are excluded from retrieval."""
        count = 0
        for rec in self._chunk_records:
            if rec.get("doc_id") == doc_id:
                if company_id is not None and rec.get("company_id") is not None:
                    if str(rec.get("company_id")) != str(company_id):
                        continue
                if company_id is not None and rec.get("company_id") is None:
                    continue
                rec["is_active"] = False
                count += 1
        return count

    def search(
        self,
        query: str,
        *,
        top_k: int = 15,
        company_id: int | str | None = None,
    ) -> list[dict[str, Any]]:
        """Search FAISS index with a normalized query embedding scoped to company."""
        cleaned = (query or "").strip()
        if not cleaned or not self.available or top_k <= 0:
            return []

        cache_key = " ".join(cleaned.casefold().split())
        with self._encode_lock:
            cached_vec = self._query_vec_cache.get(cache_key)
            if cached_vec is not None:
                self._query_vec_cache.move_to_end(cache_key)
                query_arr = cached_vec
            else:
                query_arr = _EMBED_EXECUTOR.submit(
                    self._encode_uncached,
                    cleaned,
                ).result()
                self._query_vec_cache[cache_key] = query_arr
                if len(self._query_vec_cache) > self._query_vec_cache_max:
                    self._query_vec_cache.popitem(last=False)

        if query_arr.shape[1] != self.faiss_index.d:
            raise ValueError(
                f"Query embedding dimension {query_arr.shape[1]} != FAISS dimension {self.faiss_index.d}"
            )

        fetch_k = min(max(int(top_k * 10), 100), int(self.faiss_index.ntotal))
        scores, indices = self.faiss_index.search(query_arr, fetch_k)

        results: list[dict[str, Any]] = []
        chunk_records = self._chunk_records
        num_rows = len(chunk_records)
        for score, faiss_idx in zip(scores[0], indices[0]):
            idx_int = int(faiss_idx)
            if idx_int < 0:
                continue
            chunk_row_idx = self.index_to_chunk_row.get(idx_int)
            if chunk_row_idx is None or not (0 <= chunk_row_idx < num_rows):
                continue

            row = chunk_records[chunk_row_idx]
            if not row.get("is_active", True):
                continue

            chunk_company = row.get("company_id")
            if chunk_company is not None and str(chunk_company) != str(company_id):
                continue

            results.append(
                {
                    "rank": len(results) + 1,
                    "faiss_index": idx_int,
                    "score": float(score),
                    "vector_score": float(score),
                    "chunk_id": row["chunk_id"],
                    "doc_id": row["doc_id"],
                    "company_id": chunk_company,
                    "source_type": row["source_type"],
                    "title": row["title"],
                    "chunk_index": row["chunk_index"],
                    "content": row["content"],
                    "retrieval_method": "faiss",
                }
            )
            if len(results) >= top_k:
                break
        return results
