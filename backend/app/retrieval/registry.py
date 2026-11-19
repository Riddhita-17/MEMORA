"""Centralized FastAPI lifespan container for retrieval and Knowledge Graph singletons."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, Request

from app.config import Settings
from app.retrieval.bm25_retriever import BM25Retriever
from app.retrieval.graph_store import KnowledgeGraphStore
from app.retrieval.hybrid_retriever import HybridRetriever
from app.retrieval.reranker import CrossEncoderReranker
from app.retrieval.vector_retriever import FaissVectorRetriever

logger = logging.getLogger(__name__)


class RetrievalRegistry:
    """Singleton registry initialized once during app lifespan or lazy first use."""

    def __init__(
        self,
        *,
        chunks_df: pd.DataFrame,
        chunk_lookup: dict[str, dict[str, Any]],
        vector_retriever: FaissVectorRetriever,
        bm25_retriever: BM25Retriever,
        reranker: CrossEncoderReranker,
        kg_store: KnowledgeGraphStore,
        corpus_error: str | None = None,
    ) -> None:
        self.chunks_df = chunks_df
        self.chunk_lookup = chunk_lookup
        self.vector_retriever = vector_retriever
        self.bm25_retriever = bm25_retriever
        self.reranker = reranker
        self.kg_store = kg_store
        self.corpus_error = corpus_error
        self.hybrid_retriever = HybridRetriever(
            vector_retriever=vector_retriever,
            bm25_retriever=bm25_retriever,
            reranker=reranker,
            kg_store=kg_store,
            chunk_lookup=chunk_lookup,
        )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        embedding_model: Any | None = None,
        reranker_model: Any | None = None,
        neo4j_driver: Any | None = None,
        db_session: Any | None = None,
    ) -> "RetrievalRegistry":
        """Load chunks, FAISS index, BM25, Cross-Encoder, and KG once from Settings."""
        chunks_df = pd.DataFrame()
        chunk_lookup: dict[str, dict[str, Any]] = {}
        corpus_error: str | None = None

        if settings.chunks_path.is_file():
            try:
                chunks_df = pd.read_parquet(settings.chunks_path)
                for row in chunks_df.to_dict(orient="records"):
                    cid = str(row.get("chunk_id") or "").strip()
                    if cid and cid not in chunk_lookup:
                        chunk_lookup[cid] = row
            except Exception as exc:
                logger.warning("Failed reading chunks parquet: %s", exc)
                corpus_error = str(exc)
        else:
            corpus_error = f"Missing chunks parquet: {settings.chunks_path.name}"
            logger.warning("%s", corpus_error)

        vector_retriever = FaissVectorRetriever.from_paths(
            index_path=settings.faiss_index_path,
            mapping_path=settings.faiss_mapping_path,
            chunks_df=chunks_df,
            model_name=settings.embedding_model,
            allow_download=settings.allow_model_download,
            embedding_model=embedding_model,
        )
        bm25_retriever = BM25Retriever(chunks_df)
        reranker = CrossEncoderReranker.from_config(
            model_name=settings.reranker_model,
            allow_download=settings.allow_model_download,
            model=reranker_model,
        )
        kg_store = KnowledgeGraphStore.from_config(
            entities_csv=settings.graph_entities_csv,
            relationships_csv=settings.graph_relationships_csv,
            neo4j_uri=settings.neo4j_uri,
            neo4j_user=settings.neo4j_user,
            neo4j_password=settings.neo4j_password,
            neo4j_database=settings.neo4j_database,
            neo4j_configured=settings.neo4j_configured,
            connect_timeout=settings.neo4j_connect_timeout,
            neo4j_driver=neo4j_driver,
        )

        registry = cls(
            chunks_df=chunks_df,
            chunk_lookup=chunk_lookup,
            vector_retriever=vector_retriever,
            bm25_retriever=bm25_retriever,
            reranker=reranker,
            kg_store=kg_store,
            corpus_error=corpus_error,
        )

        # Automatically sync active database chunks if session is provided or database exists
        if db_session is not None:
            registry.sync_database_chunks(db_session)
        elif getattr(settings, "database_path", None) and Path(settings.database_path).is_file():
            try:
                from app.db.session import create_db_engine, sessionmaker

                engine = create_db_engine(settings.database_path)
                factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
                with factory() as session:
                    registry.sync_database_chunks(session)
            except Exception as exc:
                logger.debug("Database chunk auto-sync skipped: %s", exc)

        return registry

    def diagnostics(self) -> dict[str, Any]:
        """Return combined non-secret diagnostics across corpus, retrieval, and KG."""
        unique_docs = (
            int(self.chunks_df["doc_id"].nunique())
            if not self.chunks_df.empty and "doc_id" in self.chunks_df.columns
            else 0
        )
        tenant_chunks = sum(
            1
            for c in self.chunk_lookup.values()
            if c.get("source_type") == "upload" and c.get("is_active", True)
        )
        return {
            "corpus": {
                "chunks_loaded": len(self.chunks_df),
                "tenant_chunks_synced": tenant_chunks,
                "unique_doc_ids": unique_docs,
                "error": self.corpus_error,
            },
            "faiss": self.vector_retriever.diagnostics(),
            "bm25": self.bm25_retriever.diagnostics(),
            "reranker": self.reranker.diagnostics(),
            "graph": self.kg_store.health_summary(),
        }

    def add_document_chunks(
        self,
        *,
        doc_id: str,
        company_id: int,
        title: str,
        chunks: list[dict[str, Any]],
        embeddings: Any | None = None,
    ) -> None:
        """Dynamically index newly uploaded document chunks into FAISS and BM25."""
        if not chunks:
            return

        formatted_chunks: list[dict[str, Any]] = []
        for c in chunks:
            cid = str(c.get("chunk_id") or "")
            chunk_dict = {
                "chunk_id": cid,
                "doc_id": doc_id,
                "company_id": company_id,
                "source_type": "upload",
                "title": title,
                "chunk_index": int(c.get("chunk_index") or 0),
                "content": str(c.get("content") or ""),
                "is_active": True,
            }
            formatted_chunks.append(chunk_dict)
            self.chunk_lookup[cid] = chunk_dict

        # Encode with SentenceTransformer if embeddings not provided
        if embeddings is None and self.vector_retriever.embedding_available:
            texts = [c["content"] for c in formatted_chunks]
            try:
                embeddings = self.vector_retriever.embedding_model.encode(
                    texts,
                    convert_to_numpy=True,
                    normalize_embeddings=True,
                    show_progress_bar=False,
                )
            except Exception as exc:
                logger.warning("Failed encoding new document chunks: %s", exc)
                embeddings = None

        if embeddings is not None and self.vector_retriever.index_loaded:
            self.vector_retriever.add_chunks(formatted_chunks, embeddings)

        if self.bm25_retriever.available:
            self.bm25_retriever.add_chunks(formatted_chunks)

    def deactivate_document(self, doc_id: str, *, company_id: int | str | None = None) -> None:
        """Deactivate all chunks and KG facts belonging to a deleted document."""
        self.vector_retriever.deactivate_document(doc_id, company_id=company_id)
        self.bm25_retriever.deactivate_document(doc_id, company_id=company_id)
        self.kg_store.remove_document_relationships(doc_id, company_id=company_id)
        for cid, chunk in list(self.chunk_lookup.items()):
            if chunk.get("doc_id") == doc_id:
                if company_id is not None and chunk.get("company_id") is not None:
                    if str(chunk.get("company_id")) != str(company_id):
                        continue
                if company_id is not None and chunk.get("company_id") is None:
                    continue
                chunk["is_active"] = False

    def sync_database_chunks(self, db_session: Any) -> int:
        """Sync active document chunks from SQLite into retrieval registry."""
        try:
            from app.db.models import Document, DocumentChunk
            active_chunks = (
                db_session.query(DocumentChunk, Document.title)
                .join(Document, DocumentChunk.doc_id == Document.doc_id)
                .filter(DocumentChunk.is_active.is_(True), Document.status != "deleted")
                .all()
            )
            chunks_to_add: list[dict[str, Any]] = []
            for chunk_row, doc_title in active_chunks:
                if chunk_row.chunk_id not in self.chunk_lookup:
                    chunks_to_add.append(
                        {
                            "chunk_id": chunk_row.chunk_id,
                            "doc_id": chunk_row.doc_id,
                            "company_id": chunk_row.company_id,
                            "source_type": "upload",
                            "title": doc_title,
                            "chunk_index": chunk_row.chunk_index,
                            "content": chunk_row.content,
                            "is_active": True,
                        }
                    )
            if chunks_to_add and self.vector_retriever.embedding_available:
                model = self.vector_retriever.embedding_model
                if model is not None:
                    texts = [c["content"] for c in chunks_to_add]
                    try:
                        import torch
                        with torch.inference_mode():
                            embs = model.encode(
                                texts,
                                convert_to_numpy=True,
                                normalize_embeddings=True,
                                show_progress_bar=False,
                                batch_size=16,
                            )
                    except (ImportError, TypeError):
                        embs = model.encode(
                            texts,
                            convert_to_numpy=True,
                            normalize_embeddings=True,
                        )
                    self.vector_retriever.add_chunks(chunks_to_add, embs)
                    self.bm25_retriever.add_chunks(chunks_to_add)
                    for c in chunks_to_add:
                        self.chunk_lookup[c["chunk_id"]] = c
            return len(chunks_to_add)
        except Exception as exc:
            logger.warning("Could not sync database chunks: %s", exc)
            return 0

    def close(self) -> None:
        """Release pooled external connections cleanly."""
        self.kg_store.close()


def ensure_app_retrieval(application: FastAPI) -> RetrievalRegistry:
    """Ensure singleton RetrievalRegistry is initialized on app.state once."""
    registry: RetrievalRegistry | None = getattr(application.state, "retrieval", None)
    if registry is None:
        settings: Settings = application.state.settings
        registry = RetrievalRegistry.from_settings(settings)
        application.state.retrieval = registry
    return registry


def dispose_app_retrieval(application: FastAPI) -> None:
    """Dispose cached retrieval and Neo4j resources during FastAPI shutdown."""
    registry: RetrievalRegistry | None = getattr(application.state, "retrieval", None)
    if registry is not None:
        registry.close()
        application.state.retrieval = None


def get_retrieval_registry(request: Request) -> RetrievalRegistry:
    """FastAPI dependency returning the app-level singleton RetrievalRegistry."""
    return ensure_app_retrieval(request.app)
