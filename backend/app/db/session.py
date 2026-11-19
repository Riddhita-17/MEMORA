"""SQLite engine, session factory, and schema initialization helpers."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from fastapi import FastAPI, Request
from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Base


def create_db_engine(database_path: Path) -> Engine:
    """Create a SQLite SQLAlchemy engine with WAL mode, busy timeout, and foreign keys enabled."""
    database_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        f"sqlite:///{database_path.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.execute("PRAGMA synchronous=NORMAL")
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
        except Exception:
            pass
        cursor.close()

    return engine


def get_sqlite_pragmas(engine: Engine) -> dict[str, object]:
    """Query and return active SQLite runtime pragma values for auditing."""
    with engine.connect() as conn:
        journal_mode = conn.execute(text("PRAGMA journal_mode")).scalar()
        busy_timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
        synchronous = conn.execute(text("PRAGMA synchronous")).scalar()
        foreign_keys = conn.execute(text("PRAGMA foreign_keys")).scalar()
    return {
        "journal_mode": str(journal_mode).lower() if journal_mode else None,
        "busy_timeout": int(busy_timeout) if busy_timeout is not None else None,
        "synchronous": int(synchronous) if synchronous is not None else None,
        "foreign_keys": int(foreign_keys) if foreign_keys is not None else None,
    }


def _ensure_user_schema_migrations(engine: Engine) -> None:
    """Safely migrate legacy SQLite user tables without altering existing accounts."""
    with engine.begin() as conn:
        columns = {
            row[1]
            for row in conn.execute(text('PRAGMA table_info("user")')).fetchall()
        }
        if columns and "session_version" not in columns:
            conn.execute(
                text(
                    'ALTER TABLE "user" '
                    "ADD COLUMN session_version INTEGER NOT NULL DEFAULT 1"
                )
            )
        if columns and "email_verified" not in columns:
            conn.execute(
                text(
                    'ALTER TABLE "user" '
                    "ADD COLUMN email_verified INTEGER NOT NULL DEFAULT 1"
                )
            )
        if columns and "email_verified_at" not in columns:
            conn.execute(
                text('ALTER TABLE "user" ADD COLUMN email_verified_at DATETIME')
            )
        if columns and "is_platform_admin" not in columns:
            conn.execute(
                text(
                    'ALTER TABLE "user" '
                    "ADD COLUMN is_platform_admin INTEGER NOT NULL DEFAULT 0"
                )
            )
        if columns and "account_scope" not in columns:
            conn.execute(
                text(
                    'ALTER TABLE "user" '
                    "ADD COLUMN account_scope VARCHAR(32) NOT NULL DEFAULT 'company'"
                )
            )
        if columns and "platform_role" not in columns:
            conn.execute(
                text(
                    'ALTER TABLE "user" '
                    "ADD COLUMN platform_role VARCHAR(32) DEFAULT NULL"
                )
            )
        if columns and "is_active" not in columns:
            conn.execute(
                text(
                    'ALTER TABLE "user" '
                    "ADD COLUMN is_active INTEGER NOT NULL DEFAULT 1"
                )
            )


def init_db(engine: Engine) -> None:
    """Create database tables and apply non-destructive schema migrations."""
    Base.metadata.create_all(bind=engine)
    _ensure_user_schema_migrations(engine)


def ensure_app_database(application: FastAPI) -> Engine:
    """Ensure SQLAlchemy engine, session factory, and tables exist on app.state."""
    engine: Engine | None = getattr(application.state, "db_engine", None)
    if engine is None:
        settings: Settings = application.state.settings
        engine = create_db_engine(settings.database_path)
        application.state.db_engine = engine
        application.state.session_factory = sessionmaker(
            bind=engine,
            autoflush=False,
            autocommit=False,
            expire_on_commit=False,
        )
        application.state.db_initialized = False

    if not getattr(application.state, "db_initialized", False):
        init_db(engine)
        application.state.db_initialized = True

    return engine


def dispose_app_database(application: FastAPI) -> None:
    """Dispose the application's SQLAlchemy engine cleanly on shutdown."""
    engine: Engine | None = getattr(application.state, "db_engine", None)
    if engine is not None:
        engine.dispose()
        application.state.db_engine = None
        application.state.session_factory = None
        application.state.db_initialized = False


def get_db(request: Request) -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy database session."""
    ensure_app_database(request.app)
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
