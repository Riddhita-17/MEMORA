"""SQLAlchemy ORM models for the fresh MEMORA Unified SQLite database."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

ROLE_SUPERADMIN = "superadmin"
ROLE_ADMIN = "admin"
ROLE_MEMBER = "member"
ROLE_MAIN_ADMIN = "main_admin"

SCOPE_PLATFORM = "platform"
SCOPE_COMPANY = "company"

ALLOWED_INVITE_ROLES = frozenset({ROLE_MEMBER, ROLE_ADMIN})
COMPANY_ADMIN_ROLES = frozenset({ROLE_ADMIN})
ADMIN_ROLES = frozenset({ROLE_SUPERADMIN, ROLE_ADMIN, ROLE_MAIN_ADMIN})


def is_admin_role(role: str | None) -> bool:
    """Return True if role is an administrative role."""
    return (role or "").strip().lower() in ADMIN_ROLES


class Base(DeclarativeBase):
    """Declarative base for MEMORA SQLAlchemy models."""


class Company(Base):
    """Organization workspace record."""

    __tablename__ = "company"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    members: Mapped[list["User"]] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class User(Base):
    """Authenticated user account scoped to a single company workspace."""

    __tablename__ = "user"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(
        String(254),
        unique=True,
        index=True,
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    role: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="admin",
    )
    session_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default="1",
    )
    email_verified: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )
    email_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_platform_admin: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
    )
    account_scope: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=SCOPE_COMPANY,
        server_default=SCOPE_COMPANY,
    )
    platform_role: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        default=None,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    company: Mapped[Company] = relationship(
        back_populates="members",
        lazy="joined",
    )

    @property
    def is_admin(self) -> bool:
        """Whether the user has administrative privileges (company or platform)."""
        return is_admin_role(self.role) or bool(self.is_platform_admin)

    @property
    def is_platform_owner(self) -> bool:
        """Whether this user has platform-level super admin authorization scope."""
        return bool(
            self.is_platform_admin
            or self.account_scope == SCOPE_PLATFORM
            or (self.role or "").strip().lower() in {ROLE_SUPERADMIN, ROLE_MAIN_ADMIN}
        )

    def is_main_admin(self, main_admin_email: str | None = None) -> bool:
        """Whether the user is the designated Main / Platform Administrator."""
        if self.is_platform_owner:
            return True
        if main_admin_email:
            return (self.email or "").strip().lower() == main_admin_email.strip().lower()
        return False


class Invitation(Base):
    """Single-use expiring workspace invitation with hashed token storage."""

    __tablename__ = "invitation"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    invited_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
    )
    email: Mapped[str] = mapped_column(
        String(254),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="member",
    )
    token_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        index=True,
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    company: Mapped[Company] = relationship(lazy="joined")


class AuthActionToken(Base):
    """Single-use expiring verification or password-reset token with hashed storage."""

    __tablename__ = "auth_action_token"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("user.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    purpose: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        index=True,
    )
    token_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        index=True,
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    user: Mapped[User] = relationship(lazy="joined")


class Document(Base):
    """Uploaded enterprise document metadata and versioning records."""

    __tablename__ = "document"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    doc_id: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        index=True,
        nullable=False,
    )
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploaded_by_user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(100), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sha256_hash: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    parent_doc_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_latest: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending",
        index=True,
    )  # pending, processing, indexed, failed, deleted
    status_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    storage_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    company: Mapped[Company] = relationship(lazy="joined")
    uploader: Mapped[User | None] = relationship(lazy="joined")
    chunks: Mapped[list["DocumentChunk"]] = relationship(
        back_populates="document",
        cascade="all, delete-orphan",
        lazy="selectin",
    )


class DocumentChunk(Base):
    """Text chunks extracted and embedded from an uploaded enterprise document."""

    __tablename__ = "document_chunk"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    chunk_id: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
    )
    doc_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("document.doc_id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    document: Mapped[Document] = relationship(back_populates="chunks", lazy="joined")


class DocumentAuditLog(Base):
    """Audit log of document lifecycle events for governance and compliance."""

    __tablename__ = "document_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    doc_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    company: Mapped[Company] = relationship(lazy="joined")
    user: Mapped[User | None] = relationship(lazy="joined")


class QueryLog(Base):
    """Persistent audit and analytics record of organizational queries."""

    __tablename__ = "query_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("company.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("user.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    query_text: Mapped[str] = mapped_column(String(1000), nullable=False)
    answer_status: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        index=True,
    )  # 'verified', 'partially_verified', 'unverified', 'insufficient_evidence', 'rate_limited'
    answerability: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="ANSWERABLE",
    )  # 'ANSWERABLE', 'PARTIALLY_ANSWERABLE', 'NOT_ANSWERABLE'
    verification_confidence: Mapped[str] = mapped_column(String(20), nullable=False, default="LOW")
    total_latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    retrieval_latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    verification_latency_ms: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    num_sources: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    num_graph_facts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    sources_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON summary of cited sources
    missing_aspects_json: Mapped[str | None] = mapped_column(Text, nullable=True)  # JSON summary of missing aspects
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        index=True,
    )

    company: Mapped[Company] = relationship(lazy="joined")
    user: Mapped[User | None] = relationship(lazy="joined")

    def to_dict(self) -> dict[str, object]:
        import json
        sources = []
        if self.sources_json:
            try:
                sources = json.loads(self.sources_json)
            except Exception:
                sources = []
        missing = []
        if self.missing_aspects_json:
            try:
                missing = json.loads(self.missing_aspects_json)
            except Exception:
                missing = []
        return {
            "query_id": self.query_id,
            "company_id": self.company_id,
            "user_id": self.user_id,
            "user_name": self.user.name if self.user else "Anonymous",
            "user_email": self.user.email if self.user else None,
            "query_text": self.query_text,
            "answer_status": self.answer_status,
            "answerability": self.answerability,
            "verification_confidence": self.verification_confidence,
            "total_latency_ms": round(float(self.total_latency_ms or 0.0), 2),
            "retrieval_latency_ms": round(float(self.retrieval_latency_ms or 0.0), 2),
            "verification_latency_ms": round(float(self.verification_latency_ms or 0.0), 2),
            "num_sources": self.num_sources or 0,
            "num_graph_facts": self.num_graph_facts or 0,
            "sources": sources,
            "missing_aspects": missing,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


