"""BM25 lexical keyword retriever over MEMORA document chunks."""

from __future__ import annotations

import re
from typing import Any

import pandas as pd
from rank_bm25 import BM25Okapi

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize_for_bm25(text: Any) -> list[str]:
    """Tokenize text into lowercase alphanumeric terms for lexical scoring."""
    if text is None:
        return []
    return _TOKEN_RE.findall(str(text).lower())


class BM25Retriever:
    """In-memory BM25Okapi keyword retriever with dynamic incremental indexing."""

    def __init__(self, chunks_df: pd.DataFrame) -> None:
        self.chunks_df = chunks_df
        self._records: list[dict[str, Any]] = []
        self._tokenized_corpus: list[list[str]] = []
        self._bm25: BM25Okapi | None = None

        if not chunks_df.empty:
            for row in chunks_df.itertuples(index=False):
                title = str(getattr(row, "title", "") or "")
                content = str(getattr(row, "content", "") or "")
                chunk_id = str(getattr(row, "chunk_id", "") or "")
                doc_id = str(getattr(row, "doc_id", "") or "")
                company_id = getattr(row, "company_id", None)
                is_active = bool(getattr(row, "is_active", True))
                tokens = tokenize_for_bm25(f"{title} {content} {doc_id} {chunk_id}")
                if not tokens:
                    tokens = ["_empty_"]
                self._tokenized_corpus.append(tokens)
                self._records.append(
                    {
                        "chunk_id": chunk_id,
                        "doc_id": doc_id,
                        "company_id": company_id,
                        "is_active": is_active,
                        "source_type": str(getattr(row, "source_type", "") or ""),
                        "title": title,
                        "chunk_index": int(getattr(row, "chunk_index", 0) or 0),
                        "content": content,
                    }
                )
            if self._tokenized_corpus:
                self._bm25 = BM25Okapi(self._tokenized_corpus)

    @property
    def available(self) -> bool:
        """Whether BM25 index is built and ready."""
        return self._bm25 is not None and bool(self._records)

    def diagnostics(self) -> dict[str, Any]:
        """Return safe lexical retriever diagnostics."""
        return {
            "available": self.available,
            "num_chunks": len(self._records),
        }

    def add_chunks(self, new_chunks: list[dict[str, Any]]) -> None:
        """Add new chunks dynamically to the BM25 index and rebuild."""
        if not new_chunks:
            return

        for chunk in new_chunks:
            title = str(chunk.get("title") or "")
            content = str(chunk.get("content") or "")
            chunk_id = str(chunk.get("chunk_id") or "")
            doc_id = str(chunk.get("doc_id") or "")
            company_id = chunk.get("company_id")
            tokens = tokenize_for_bm25(f"{title} {content} {doc_id} {chunk_id}")
            if not tokens:
                tokens = ["_empty_"]
            self._tokenized_corpus.append(tokens)
            self._records.append(
                {
                    "chunk_id": chunk_id,
                    "doc_id": doc_id,
                    "company_id": company_id,
                    "is_active": bool(chunk.get("is_active", True)),
                    "source_type": str(chunk.get("source_type") or "upload"),
                    "title": title,
                    "chunk_index": int(chunk.get("chunk_index") or 0),
                    "content": content,
                }
            )

        if self._tokenized_corpus:
            self._bm25 = BM25Okapi(self._tokenized_corpus)

    def deactivate_document(self, doc_id: str, *, company_id: int | str | None = None) -> int:
        """Deactivate all chunks belonging to doc_id so they are excluded from BM25 retrieval."""
        count = 0
        for rec in self._records:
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
        """Retrieve keyword-matching chunks sorted descending by BM25 score, scoped to company."""
        if not self.available or top_k <= 0:
            return []

        tokens = tokenize_for_bm25(query)
        if not tokens:
            return []

        raw_scores = self._bm25.get_scores(tokens)

        def _item_score(idx: int) -> float:
            val = float(raw_scores[idx])
            if val <= 0.0:
                return 0.0
            rec = self._records[idx]
            c_comp = rec.get("company_id")
            if company_id is not None and c_comp is not None and str(c_comp) == str(company_id):
                return val * 1.5
            return val

        ranked_indices = sorted(
            (idx for idx, val in enumerate(raw_scores) if float(val) > 0.0),
            key=_item_score,
            reverse=True,
        )

        results: list[dict[str, Any]] = []
        for idx in ranked_indices:
            base = self._records[idx]
            if not base.get("is_active", True):
                continue

            chunk_company = base.get("company_id")
            if chunk_company is not None and str(chunk_company) != str(company_id):
                continue

            score_val = _item_score(idx)
            results.append(
                {
                    "rank": len(results) + 1,
                    "score": score_val,
                    "bm25_score": score_val,
                    **base,
                    "retrieval_method": "bm25",
                }
            )
            if len(results) >= top_k:
                break
        return results
