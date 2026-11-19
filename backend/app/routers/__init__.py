"""FastAPI route modules for MEMORA unified backend."""

from app.routers.analytics import router as analytics_router
from app.routers.auth import router as auth_router
from app.routers.company import router as company_router
from app.routers.documents import router as documents_router
from app.routers.graph import router as graph_router
from app.routers.rag import router as rag_router
from app.routers.retrieval import router as retrieval_router

__all__ = [
    "analytics_router",
    "auth_router",
    "company_router",
    "documents_router",
    "graph_router",
    "rag_router",
    "retrieval_router",
]
