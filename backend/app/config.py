"""Centralized configuration and path management for MEMORA Unified."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[1]
PROJECT_ROOT = BACKEND_DIR.parent
DATA_DIR = BACKEND_DIR / "data"
MODELS_DIR = BACKEND_DIR / "models"
INSTANCE_DIR = BACKEND_DIR / "instance"
ENV_FILE = BACKEND_DIR / ".env"

# Ensure local Hugging Face model cache defaults to models/huggingface if present
if "HF_HOME" not in os.environ and (MODELS_DIR / "huggingface").exists():
    os.environ["HF_HOME"] = str(MODELS_DIR / "huggingface")
if "SENTENCE_TRANSFORMERS_HOME" not in os.environ and (MODELS_DIR / "huggingface").exists():
    os.environ["SENTENCE_TRANSFORMERS_HOME"] = str(MODELS_DIR / "huggingface")

_PLACEHOLDER_PREFIXES = ("change-me", "your-", "<your-")
_INSECURE_SECRET_VALUES = frozenset(
    {
        "dev-only-change-this-before-deployment",
        "secret",
        "changeme",
        "default",
        "dev-secret",
    }
)


def _is_real_secret(value: str | None) -> bool:
    """Return True when an env value is non-empty and not a template/dev placeholder."""
    if not value:
        return False
    cleaned = value.strip()
    if not cleaned:
        return False
    lowered = cleaned.lower()
    if lowered in _INSECURE_SECRET_VALUES:
        return False
    return not any(lowered.startswith(prefix) for prefix in _PLACEHOLDER_PREFIXES)


def _parse_bool(value: str | None, default: bool = False) -> bool:
    """Parse common boolean strings from environment variables."""
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


_DEFAULT_CORS_ORIGINS = ("http://localhost:5173", "http://127.0.0.1:5173")


def _parse_origins(raw: str | None) -> list[str]:
    """Parse comma-separated CORS origins cleanly, normalizing trailing slashes."""
    if not raw or not raw.strip():
        return list(_DEFAULT_CORS_ORIGINS)
    origins = [item.strip().rstrip("/") for item in raw.split(",") if item.strip()]
    return origins or list(_DEFAULT_CORS_ORIGINS)


@dataclass(frozen=True)
class Settings:
    """Application settings resolved safely relative to memora_unified/backend."""

    env: str = "development"
    secret_key: str = ""
    session_cookie_secure: bool = False
    session_cookie_samesite: str = "lax"
    session_ttl_seconds: int = 8 * 60 * 60
    login_max_attempts: int = 5
    login_window_seconds: int = 300
    login_cooldown_seconds: int = 60
    require_email_verification: bool = True
    email_mode: str = "dev_outbox"
    email_dev_dir: Path = INSTANCE_DIR / "dev_emails"
    email_from: str = "no-reply@memora.local"
    frontend_base_url: str = "http://localhost:5173"
    invite_ttl_hours: int = 72
    email_verify_ttl_hours: int = 24
    password_reset_ttl_minutes: int = 30
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    cors_origins: list[str] = field(default_factory=lambda: list(_DEFAULT_CORS_ORIGINS))
    log_format: str = "text"
    trusted_proxies: list[str] = field(default_factory=lambda: ["127.0.0.1", "::1"])
    rate_limit_backend: str = "in_memory"
    redis_url: str = "redis://localhost:6379/0"
    rate_limit_max_buckets: int = 10000
    main_admin_email: str = "tingareriddhita18@gmail.com"
    platform_admin_email: str = "tingareriddhita18@gmail.com"

    # Storage paths
    backend_dir: Path = BACKEND_DIR
    project_root: Path = PROJECT_ROOT
    data_dir: Path = DATA_DIR
    models_dir: Path = MODELS_DIR
    instance_dir: Path = INSTANCE_DIR
    database_path: Path = INSTANCE_DIR / "memora_accounts.db"

    # Corpus & KG data assets
    chunks_path: Path = DATA_DIR / "MEMORA_chunks.parquet"
    cleaned_docs_path: Path = DATA_DIR / "MEMORA_cleaned_documents.parquet"
    raw_docs_path: Path = DATA_DIR / "MEMORA_raw_documents.parquet"
    entities_parquet_path: Path = DATA_DIR / "MEMORA_entities.parquet"
    graph_entities_csv: Path = DATA_DIR / "MEMORA_graph_entities.csv"
    graph_relationships_csv: Path = DATA_DIR / "MEMORA_graph_relationships.csv"

    # Model / index assets
    faiss_index_path: Path = MODELS_DIR / "MEMORA_faiss.index"
    faiss_mapping_path: Path = MODELS_DIR / "MEMORA_faiss_mapping.csv"
    embeddings_path: Path = MODELS_DIR / "MEMORA_embeddings.npy"

    # External services
    neo4j_uri: str = "neo4j://127.0.0.1:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"
    groq_api_key: str = ""
    groq_model: str = "qwen/qwen3.8-27b"

    # Embedding / reranker / model loading
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    reranker_model: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    allow_model_download: bool = False
    neo4j_connect_timeout: float = 2.0

    @property
    def sqlalchemy_database_url(self) -> str:
        """Return a normalized SQLite SQLAlchemy URL."""
        return f"sqlite:///{self.database_path.as_posix()}"

    @property
    def neo4j_configured(self) -> bool:
        """Whether Neo4j credentials appear configured."""
        return bool(self.neo4j_uri.strip() and _is_real_secret(self.neo4j_password))

    @property
    def groq_configured(self) -> bool:
        """Whether a non-placeholder Groq API key is configured."""
        return _is_real_secret(self.groq_api_key)

    @property
    def is_production(self) -> bool:
        """Whether the application is configured for production deployment."""
        return self.env.strip().lower() in {"production", "prod"}

    @property
    def cookie_samesite(self) -> str:
        """Effective SameSite policy for session and CSRF cookies ('lax', 'strict', or 'none')."""
        return (self.session_cookie_samesite or "lax").strip().lower()

    @property
    def session_secret_configured(self) -> bool:
        """Whether an explicit session signing key is configured."""
        return _is_real_secret(self.secret_key)

    def is_main_admin_email(self, email: str | None) -> bool:
        """Return True if the given email matches the designated Main Admin email."""
        return self.is_platform_admin_email(email)

    def is_platform_admin_email(self, email: str | None) -> bool:
        """Return True if the given email matches the designated Platform Super Admin email."""
        if not email or not isinstance(email, str):
            return False
        clean = email.strip().lower()
        return clean in {
            self.platform_admin_email.strip().lower(),
            self.main_admin_email.strip().lower(),
        }

    def validate_runtime(self) -> None:
        """Fail safely if required runtime or production configuration is missing or insecure."""
        # Rate limiting backend validation applies across all environments
        if self.rate_limit_backend not in {"in_memory", "redis"}:
            raise RuntimeError(
                f"Invalid configuration: MEMORA_RATE_LIMIT_BACKEND must be 'in_memory' or 'redis' (got '{self.rate_limit_backend}')."
            )
        if self.rate_limit_backend == "redis":
            if not self.redis_url or not self.redis_url.strip():
                raise RuntimeError(
                    "Invalid configuration: MEMORA_REDIS_URL must be configured when MEMORA_RATE_LIMIT_BACKEND='redis'."
                )
            try:
                import redis  # noqa: F401
            except ImportError as exc:
                raise RuntimeError(
                    "Invalid configuration: MEMORA_RATE_LIMIT_BACKEND is set to 'redis', "
                    "but the 'redis' python package is not installed."
                ) from exc

        if not self.is_production:
            return
        if not self.session_secret_configured or len(self.secret_key.strip()) < 32:
            raise RuntimeError(
                "Invalid production configuration: MEMORA_SECRET_KEY must be set to a "
                "non-placeholder random secret of at least 32 characters."
            )

        # Reject localhost frontend URLs in production
        parsed_front = urlparse(self.frontend_base_url)
        front_host = (parsed_front.hostname or "").lower().strip()
        if not front_host or front_host in {"localhost", "127.0.0.1", "0.0.0.0"} or parsed_front.scheme not in {"http", "https"}:
            raise RuntimeError(
                f"Invalid production configuration: MEMORA_FRONTEND_BASE_URL must be set to a valid non-localhost URL "
                f"(got '{self.frontend_base_url}')."
            )

        # Require explicit production CORS origins (not empty and not solely localhost)
        if not self.cors_origins:
            raise RuntimeError(
                "Invalid production configuration: MEMORA_CORS_ORIGINS must be configured with at least one trusted origin."
            )
        non_local_cors = [
            orig for orig in self.cors_origins
            if (urlparse(orig).hostname or "").lower().strip() not in {"localhost", "127.0.0.1", "0.0.0.0"}
        ]
        if not non_local_cors:
            raise RuntimeError(
                "Invalid production configuration: MEMORA_CORS_ORIGINS contains only localhost origins. "
                "At least one production domain must be configured."
            )

        # Email delivery requirements in production
        if self.require_email_verification:
            if self.email_mode != "smtp":
                raise RuntimeError(
                    f"Invalid production configuration: MEMORA_EMAIL_MODE must be set to 'smtp' when "
                    f"email verification is enabled in production (got '{self.email_mode}')."
                )
            if not self.smtp_host or not self.smtp_host.strip():
                raise RuntimeError(
                    "Invalid production configuration: MEMORA_SMTP_HOST must be set to a valid hostname "
                    "when MEMORA_EMAIL_MODE=smtp in production."
                )
            if not (1 <= self.smtp_port <= 65535):
                raise RuntimeError(
                    f"Invalid production configuration: MEMORA_SMTP_PORT must be between 1 and 65535 (got {self.smtp_port})."
                )

    def asset_status(self) -> dict[str, bool]:
        """Check presence of canonical corpus, KG, and vector files."""
        return {
            "chunks_parquet": self.chunks_path.is_file(),
            "cleaned_documents_parquet": self.cleaned_docs_path.is_file(),
            "raw_documents_parquet": self.raw_docs_path.is_file(),
            "entities_parquet": self.entities_parquet_path.is_file(),
            "graph_entities_csv": self.graph_entities_csv.is_file(),
            "graph_relationships_csv": self.graph_relationships_csv.is_file(),
            "faiss_index": self.faiss_index_path.is_file(),
            "faiss_mapping": self.faiss_mapping_path.is_file(),
            "embeddings_npy": self.embeddings_path.is_file(),
            "sqlite_db_initialized": self.database_path.is_file(),
        }

    def safe_summary(self) -> dict[str, object]:
        """Return non-sensitive configuration metadata for diagnostics and /health."""
        parsed_neo4j = urlparse(self.neo4j_uri)
        assets = self.asset_status()
        required_assets_ready = all(
            assets[key]
            for key in (
                "chunks_parquet",
                "cleaned_documents_parquet",
                "graph_entities_csv",
                "graph_relationships_csv",
                "faiss_index",
                "faiss_mapping",
            )
        )
        return {
            "env": self.env,
            "cors_origins": self.cors_origins,
            "required_assets_ready": required_assets_ready,
            "assets": assets,
            "external_services": {
                "neo4j": {
                    "configured": self.neo4j_configured,
                    "scheme": parsed_neo4j.scheme or "unknown",
                    "host": parsed_neo4j.hostname or "unknown",
                    "port": parsed_neo4j.port,
                    "database": self.neo4j_database,
                    "fallback_strategy": "verified_csv_networkx",
                },
                "groq": {
                    "configured": self.groq_configured,
                    "model": self.groq_model,
                    "fallback_strategy": "retrieval_and_graph_facts_only",
                },
            },
            "auth": {
                "session_secret_configured": self.session_secret_configured,
                "sqlite_db_initialized": assets["sqlite_db_initialized"],
                "session_lifetime_hours": self.session_ttl_seconds // 3600,
                "cookie_httponly": True,
                "cookie_samesite": self.cookie_samesite,
                "cookie_secure": self.session_cookie_secure,
                "csrf_protection_enabled": True,
                "server_session_revocation_enabled": True,
                "login_rate_limit_max_attempts": self.login_max_attempts,
                "login_rate_limit_cooldown_seconds": self.login_cooldown_seconds,
                "email_verification_required": self.require_email_verification,
                "email_mode": self.email_mode,
                "log_format": self.log_format,
                "trusted_proxies": self.trusted_proxies,
                "rate_limit_backend": self.rate_limit_backend,
                "main_admin_email": self.main_admin_email,
                "platform_admin_email": self.platform_admin_email,
            },
        }


def load_settings(env_path: Path | None = None) -> Settings:
    """Load Settings from backend/.env (when present) and process environment."""
    target_env = env_path if env_path is not None else ENV_FILE
    if target_env.is_file():
        load_dotenv(dotenv_path=target_env, override=False)

    env_name = os.getenv("MEMORA_ENV", "development").strip() or "development"
    is_prod = env_name.lower() in {"production", "prod"}
    raw_cookie_secure = os.getenv("MEMORA_SESSION_COOKIE_SECURE")
    if raw_cookie_secure is not None and raw_cookie_secure.strip():
        cookie_secure = _parse_bool(raw_cookie_secure, default=is_prod)
    else:
        cookie_secure = is_prod

    raw_cookie_samesite = os.getenv("MEMORA_COOKIE_SAMESITE")
    if raw_cookie_samesite and raw_cookie_samesite.strip():
        parsed_samesite = raw_cookie_samesite.strip().lower()
        if parsed_samesite in {"lax", "strict", "none"}:
            cookie_samesite = parsed_samesite
        else:
            cookie_samesite = "none" if is_prod else "lax"
    else:
        cookie_samesite = "none" if is_prod else "lax"

    # SameSite=None requires Secure=True in all modern browsers and specs
    if cookie_samesite == "none":
        cookie_secure = True

    raw_db = os.getenv("MEMORA_DATABASE_PATH", "instance/memora_accounts.db").strip()
    db_path = Path(raw_db)
    if not db_path.is_absolute():
        db_path = (BACKEND_DIR / db_path).resolve()

    login_max_attempts = max(
        1,
        int(os.getenv("MEMORA_LOGIN_MAX_ATTEMPTS", "5").strip() or "5"),
    )
    login_window_seconds = max(
        10,
        int(os.getenv("MEMORA_LOGIN_WINDOW_SECONDS", "300").strip() or "300"),
    )
    login_cooldown_seconds = max(
        5,
        int(os.getenv("MEMORA_LOGIN_COOLDOWN_SECONDS", "60").strip() or "60"),
    )
    raw_email_dev_dir = os.getenv(
        "MEMORA_EMAIL_DEV_DIR", "instance/dev_emails"
    ).strip() or "instance/dev_emails"
    email_dev_dir = Path(raw_email_dev_dir)
    if not email_dev_dir.is_absolute():
        email_dev_dir = (BACKEND_DIR / email_dev_dir).resolve()

    raw_smtp_host = os.getenv("MEMORA_SMTP_HOST", "").strip()
    raw_smtp_username = os.getenv("MEMORA_SMTP_USERNAME", "").strip()
    raw_email_mode = os.getenv("MEMORA_EMAIL_MODE")
    if raw_email_mode is not None and raw_email_mode.strip():
        email_mode = raw_email_mode.strip().lower()
        if email_mode not in {"dev_outbox", "smtp"}:
            email_mode = "dev_outbox"
    elif raw_smtp_host:
        # Automatically select SMTP mode when an SMTP host is configured and no explicit mode override is set
        email_mode = "smtp"
    else:
        email_mode = "dev_outbox"

    raw_email_from = os.getenv("MEMORA_EMAIL_FROM", "").strip()
    if raw_email_from:
        email_from = raw_email_from
    elif raw_smtp_username and "@" in raw_smtp_username:
        # Default From address to the authenticated SMTP user to avoid provider/SPF rejection
        email_from = raw_smtp_username
    else:
        email_from = "no-reply@memora.local"
    invite_ttl_hours = max(
        1,
        int(os.getenv("MEMORA_INVITE_TTL_HOURS", "72").strip() or "72"),
    )
    email_verify_ttl_hours = max(
        1,
        int(os.getenv("MEMORA_EMAIL_VERIFY_TTL_HOURS", "24").strip() or "24"),
    )
    password_reset_ttl_minutes = max(
        5,
        int(os.getenv("MEMORA_PASSWORD_RESET_TTL_MINUTES", "30").strip() or "30"),
    )
    smtp_port = int(os.getenv("MEMORA_SMTP_PORT", "587").strip() or "587")

    smtp_use_tls = _parse_bool(os.getenv("MEMORA_SMTP_USE_TLS"), default=True)
    smtp_use_ssl_env = os.getenv("MEMORA_SMTP_USE_SSL")
    if smtp_use_ssl_env is not None and smtp_use_ssl_env.strip():
        smtp_use_ssl = _parse_bool(smtp_use_ssl_env, default=False)
    else:
        smtp_use_ssl = (smtp_port == 465)

    default_log_format = "json" if is_prod else "text"
    raw_log_format = os.getenv("MEMORA_LOG_FORMAT", default_log_format).strip().lower()
    log_format = raw_log_format if raw_log_format in {"json", "text"} else default_log_format

    raw_proxies = os.getenv("MEMORA_TRUSTED_PROXIES") or os.getenv("MEMORA_FORWARDED_ALLOW_IPS")
    if raw_proxies and raw_proxies.strip():
        trusted_proxies = [p.strip() for p in raw_proxies.split(",") if p.strip()]
    else:
        trusted_proxies = ["127.0.0.1", "::1"]

    rate_limit_backend = (
        os.getenv("MEMORA_RATE_LIMIT_BACKEND", "in_memory").strip().lower()
        or "in_memory"
    )
    redis_url = os.getenv("MEMORA_REDIS_URL", "redis://localhost:6379/0").strip() or "redis://localhost:6379/0"
    rate_limit_max_buckets = max(
        100,
        int(os.getenv("MEMORA_RATE_LIMIT_MAX_BUCKETS", "10000").strip() or "10000"),
    )
    main_admin_email = (
        os.getenv("MEMORA_MAIN_ADMIN_EMAIL", "tingareriddhita18@gmail.com").strip()
        or "tingareriddhita18@gmail.com"
    )
    platform_admin_email = (
        os.getenv("MEMORA_PLATFORM_ADMIN_EMAIL", main_admin_email).strip()
        or main_admin_email
    )

    frontend_base_url = (
        os.getenv("MEMORA_FRONTEND_BASE_URL", "http://localhost:5173")
        .strip()
        .rstrip("/")
        or "http://localhost:5173"
    )
    cors_origins = _parse_origins(os.getenv("MEMORA_CORS_ORIGINS"))
    front_parsed = urlparse(frontend_base_url)
    if front_parsed.scheme and front_parsed.netloc:
        front_origin = f"{front_parsed.scheme}://{front_parsed.netloc}".rstrip("/")
        if front_origin not in cors_origins:
            cors_origins.append(front_origin)

    return Settings(
        env=env_name,
        secret_key=os.getenv("MEMORA_SECRET_KEY", "").strip(),
        session_cookie_secure=cookie_secure,
        session_cookie_samesite=cookie_samesite,
        login_max_attempts=login_max_attempts,
        login_window_seconds=login_window_seconds,
        login_cooldown_seconds=login_cooldown_seconds,
        require_email_verification=_parse_bool(
            os.getenv("MEMORA_REQUIRE_EMAIL_VERIFICATION"),
            default=True,
        ),
        email_mode=email_mode,
        email_dev_dir=email_dev_dir,
        email_from=email_from,
        frontend_base_url=frontend_base_url,
        invite_ttl_hours=invite_ttl_hours,
        email_verify_ttl_hours=email_verify_ttl_hours,
        password_reset_ttl_minutes=password_reset_ttl_minutes,
        smtp_host=os.getenv("MEMORA_SMTP_HOST", "").strip(),
        smtp_port=smtp_port,
        smtp_username=os.getenv("MEMORA_SMTP_USERNAME", "").strip(),
        smtp_password=os.getenv("MEMORA_SMTP_PASSWORD", "").strip(),
        smtp_use_tls=smtp_use_tls,
        smtp_use_ssl=smtp_use_ssl,
        cors_origins=cors_origins,
        log_format=log_format,
        trusted_proxies=trusted_proxies,
        rate_limit_backend=rate_limit_backend,
        redis_url=redis_url,
        rate_limit_max_buckets=rate_limit_max_buckets,
        main_admin_email=main_admin_email,
        platform_admin_email=platform_admin_email,
        database_path=db_path,
        neo4j_uri=os.getenv("NEO4J_URI", "neo4j://127.0.0.1:7687").strip(),
        neo4j_user=os.getenv("NEO4J_USER", "neo4j").strip(),
        neo4j_password=os.getenv("NEO4J_PASSWORD", "").strip(),
        neo4j_database=os.getenv("NEO4J_DATABASE", "neo4j").strip() or "neo4j",
        groq_api_key=os.getenv("GROQ_API_KEY", "").strip(),
        groq_model=os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b").strip()
        or "qwen/qwen3.8-27b",
        embedding_model=os.getenv(
            "EMBEDDING_MODEL",
            "sentence-transformers/all-MiniLM-L6-v2",
        ).strip(),
        reranker_model=os.getenv(
            "RERANKER_MODEL",
            "cross-encoder/ms-marco-MiniLM-L-6-v2",
        ).strip(),
        allow_model_download=_parse_bool(
            os.getenv("MEMORA_ALLOW_MODEL_DOWNLOAD"),
            default=True,
        ),
        neo4j_connect_timeout=float(
            os.getenv("NEO4J_CONNECT_TIMEOUT", "2.0").strip() or "2.0"
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return load_settings()


def check_config(settings: Settings | None = None) -> dict[str, object]:
    """Perform a fast pre-flight configuration audit without loading ML models."""
    cfg = settings or get_settings()
    cfg.validate_runtime()
    assets = cfg.asset_status()
    return {
        "status": "valid",
        "env": cfg.env,
        "is_production": cfg.is_production,
        "frontend_base_url": cfg.frontend_base_url,
        "cors_origins": cfg.cors_origins,
        "database_path": str(cfg.database_path),
        "database_exists": assets["sqlite_db_initialized"],
        "main_admin_email": cfg.main_admin_email,
        "platform_admin_email": cfg.platform_admin_email,
        "email_mode": cfg.email_mode,
        "email_verification_required": cfg.require_email_verification,
        "smtp_configured": bool(cfg.smtp_host),
        "smtp_host": cfg.smtp_host or "(none)",
        "smtp_port": cfg.smtp_port,
        "smtp_use_ssl": cfg.smtp_use_ssl,
        "smtp_use_tls": cfg.smtp_use_tls,
        "groq_configured": cfg.groq_configured,
        "neo4j_configured": cfg.neo4j_configured,
        "assets_ready": all(
            assets[k]
            for k in (
                "chunks_parquet",
                "cleaned_documents_parquet",
                "graph_entities_csv",
                "graph_relationships_csv",
                "faiss_index",
                "faiss_mapping",
            )
        ),
    }


if __name__ == "__main__":
    import sys

    try:
        res = check_config()
        print("MEMORA Configuration Audit: PASS")
        for key, val in res.items():
            print(f"  {key}: {val}")
        sys.exit(0)
    except Exception as exc:
        print(f"MEMORA Configuration Audit: FAIL -> {exc}", file=sys.stderr)
        sys.exit(1)
