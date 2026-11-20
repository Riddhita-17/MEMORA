"""FastAPI application entry point for MEMORA Unified (Auth, KG, Hybrid Retrieval & RAG)."""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import time

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import Settings, get_settings
from app.db.session import dispose_app_database, ensure_app_database
from app.logging import (
    configure_logging,
    request_id_var,
    sanitize_log_message,
    validate_or_generate_request_id,
)
from app.rag.llm_provider import ensure_app_llm_provider
from app.retrieval.registry import dispose_app_retrieval, ensure_app_retrieval
from app.routers import (
    analytics_router,
    auth_router,
    company_router,
    documents_router,
    graph_router,
    rag_router,
    retrieval_router,
)
from app.routers.domain import router as domain_router
from app.routers.platform import router as platform_router
from app.services.bootstrap_admin import bootstrap_platform_admin
from app.services.domain_catalog import (
    dispose_app_domain_catalog,
    ensure_app_domain_catalog,
)
from app.services.kg_expansion import expand_knowledge_graph
from app.services.email_service import build_email_service
from app.services.rate_limit import (
    ActionRateLimiter,
    LoginRateLimiter,
    build_rate_limit_backend,
    resolve_client_ip,
)
from app.services.security import (
    CSRF_COOKIE_NAME,
    CSRF_HEADER_NAME,
    SESSION_COOKIE_NAME,
    build_trusted_origins,
    extract_origin,
    resolve_session_secret,
    verify_csrf_token,
    verify_session_token,
)

_UNSAFE_HTTP_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
_CSRF_LOGIN_EXEMPT_PATHS = {"/auth/login", "/auth/register"}
logger = logging.getLogger("app.request")


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings if settings is not None else get_settings()
    session_secret = resolve_session_secret(resolved_settings)
    configure_logging(
        is_production=resolved_settings.is_production,
        log_format=resolved_settings.log_format,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        ensure_app_database(application)
        session_factory = getattr(application.state, "session_factory", None)
        if session_factory is not None:
            with session_factory() as session:
                try:
                    bootstrap_platform_admin(session, resolved_settings)
                except Exception as exc:
                    logger.warning("Platform admin bootstrap check skipped or failed: %s", exc)
        retrieval = ensure_app_retrieval(application)
        if session_factory is not None and hasattr(retrieval, "sync_database_chunks"):
            with session_factory() as session:
                retrieval.sync_database_chunks(session)
        ensure_app_llm_provider(application)
        ensure_app_domain_catalog(application)
        try:
            if hasattr(resolved_settings, "entities_parquet_path") and resolved_settings.entities_parquet_path.is_file():
                domain_cat = getattr(application.state, "domain_catalog", None)
                kg_store = retrieval.kg_store if retrieval is not None else None
                expand_knowledge_graph(
                    entities_parquet_path=resolved_settings.entities_parquet_path,
                    kg_store=kg_store,
                    domain_catalog=domain_cat,
                    min_frequency=2,
                )
        except Exception as exc:
            logger.warning("Controlled KG expansion skipped or failed: %s", exc)
        try:
            yield
        finally:
            email_service = getattr(application.state, "email_service", None)
            if email_service is not None and hasattr(email_service, "dispose"):
                email_service.dispose()
            dispose_app_domain_catalog(application)
            application.state.llm_provider = None
            dispose_app_retrieval(application)
            dispose_app_database(application)

    application = FastAPI(
        title="MEMORA Unified API",
        description=(
            "Unified Knowledge Graph, Hybrid Retrieval, Grounded RAG, "
            "and Organizational Intelligence Platform"
        ),
        version="0.5.0-phase5",
        lifespan=lifespan,
    )

    application.state.settings = resolved_settings
    application.state.session_secret = session_secret

    rate_limit_backend = build_rate_limit_backend(
        backend_type=resolved_settings.rate_limit_backend,
        redis_url=resolved_settings.redis_url,
        max_buckets=resolved_settings.rate_limit_max_buckets,
    )
    application.state.rate_limit_backend = rate_limit_backend
    application.state.login_rate_limiter = LoginRateLimiter(
        max_attempts=resolved_settings.login_max_attempts,
        window_seconds=resolved_settings.login_window_seconds,
        cooldown_seconds=resolved_settings.login_cooldown_seconds,
        backend=rate_limit_backend,
    )
    application.state.action_rate_limiter = ActionRateLimiter(
        max_requests=resolved_settings.login_max_attempts,
        window_seconds=resolved_settings.login_window_seconds,
        backend=rate_limit_backend,
    )
    application.state.email_service = build_email_service(resolved_settings)

    @application.middleware("http")
    async def request_correlation_and_logging_middleware(request: Request, call_next):
        """Enforce safe request correlation IDs, resolve proxy client IP, and log structured metrics."""
        raw_req_id = request.headers.get("x-request-id")
        req_id = validate_or_generate_request_id(raw_req_id)
        request.state.request_id = req_id
        token = request_id_var.set(req_id)

        settings_obj: Settings = getattr(request.app.state, "settings", resolved_settings)
        client_host = request.client.host if request.client else None
        client_ip = resolve_client_ip(
            client_host,
            request.headers.get("x-forwarded-for"),
            settings_obj.trusted_proxies,
        )
        request.state.client_ip = client_ip

        start_time = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception as exc:
            duration_ms = (time.perf_counter() - start_time) * 1000
            logger.error(
                "Unhandled error in %s %s [%s] after %.2fms: %s",
                request.method,
                request.url.path,
                req_id,
                duration_ms,
                sanitize_log_message(str(exc)),
                exc_info=True,
            )
            raise
        else:
            duration_ms = (time.perf_counter() - start_time) * 1000
            response.headers["X-Request-ID"] = req_id
            logger.info(
                "%s %s %d - %.2fms",
                request.method,
                request.url.path,
                response.status_code,
                duration_ms,
            )
            return response
        finally:
            request_id_var.reset(token)

    @application.middleware("http")
    async def security_headers_middleware(request: Request, call_next):
        """Inject production-hardened HTTP security headers."""
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

        # Strict-Transport-Security only when served over HTTPS in production
        settings_obj: Settings = getattr(request.app.state, "settings", None)
        if settings_obj and settings_obj.is_production:
            is_https = (
                request.url.scheme == "https"
                or request.headers.get("x-forwarded-proto", "").lower() == "https"
            )
            if is_https:
                response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        req_id = getattr(request.state, "request_id", None)
        if req_id and "X-Request-ID" not in response.headers:
            response.headers["X-Request-ID"] = req_id

        return response

    @application.middleware("http")
    async def csrf_and_origin_protection(request: Request, call_next):
        """Enforce trusted Origin/Referer and double-submit CSRF tokens on unsafe requests."""
        if request.method.upper() in _UNSAFE_HTTP_METHODS:
            settings_obj: Settings = request.app.state.settings
            request_origin = f"{request.url.scheme}://{request.url.netloc}"
            trusted_origins = build_trusted_origins(
                settings_obj.cors_origins,
                request_origin,
            )

            req_id = getattr(request.state, "request_id", None) or validate_or_generate_request_id(
                request.headers.get("x-request-id")
            )
            headers = {"X-Request-ID": req_id}

            raw_origin = request.headers.get("origin")
            raw_referer = request.headers.get("referer")
            if raw_origin is not None:
                parsed_origin = extract_origin(raw_origin)
                if parsed_origin is None or parsed_origin not in trusted_origins:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={
                            "error": "Cross-origin request rejected.",
                            "detail": "Cross-origin request rejected.",
                        },
                        headers=headers,
                    )
            elif raw_referer is not None:
                parsed_referer = extract_origin(raw_referer)
                if parsed_referer is None or parsed_referer not in trusted_origins:
                    return JSONResponse(
                        status_code=status.HTTP_403_FORBIDDEN,
                        content={
                            "error": "Cross-origin request rejected.",
                            "detail": "Cross-origin request rejected.",
                        },
                        headers=headers,
                    )

            session_cookie = request.cookies.get(SESSION_COOKIE_NAME)
            if session_cookie and request.url.path not in _CSRF_LOGIN_EXEMPT_PATHS:
                claims = verify_session_token(
                    session_cookie,
                    secret_key=request.app.state.session_secret,
                    max_age=settings_obj.session_ttl_seconds,
                )
                if claims is not None:
                    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
                    csrf_header = request.headers.get(CSRF_HEADER_NAME)
                    if not verify_csrf_token(
                        csrf_cookie,
                        csrf_header,
                        secret_key=request.app.state.session_secret,
                        user_id=claims.user_id,
                        session_version=claims.session_version,
                        max_age=settings_obj.session_ttl_seconds,
                    ):
                        return JSONResponse(
                            status_code=status.HTTP_403_FORBIDDEN,
                            content={
                                "error": "CSRF verification failed.",
                                "detail": "CSRF verification failed.",
                            },
                            headers=headers,
                        )

        return await call_next(request)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            CSRF_HEADER_NAME,
            "X-Requested-With",
            "X-Company-ID",
            "Authorization",
            "X-Request-ID",
        ],
        expose_headers=[
            "X-Request-ID",
            CSRF_HEADER_NAME,
        ],
    )

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(
        request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        """Normalize FastAPI HTTP errors to include the frontend's expected 'error' key and X-Request-ID."""
        req_id = getattr(request.state, "request_id", None) or validate_or_generate_request_id(
            request.headers.get("x-request-id")
        )
        message = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        headers = dict(exc.headers) if exc.headers else {}
        headers["X-Request-ID"] = req_id
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": message, "detail": exc.detail},
            headers=headers,
        )

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(
        request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        """Format Pydantic validation failures safely without echoing raw inputs and attach X-Request-ID."""
        req_id = getattr(request.state, "request_id", None) or validate_or_generate_request_id(
            request.headers.get("x-request-id")
        )
        sanitized_errors = [
            {key: value for key, value in err.items() if key != "input"}
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "error": "Invalid request payload.",
                "detail": sanitized_errors,
            },
            headers={"X-Request-ID": req_id},
        )

    @application.exception_handler(Exception)
    async def generic_exception_handler(
        request: Request,
        exc: Exception,
    ) -> JSONResponse:
        """Catch-all unhandled exception handler returning sanitized generic 500 error."""
        req_id = getattr(request.state, "request_id", None) or validate_or_generate_request_id(
            request.headers.get("x-request-id")
        )
        logger.error(
            "Unhandled server exception during %s %s [request_id=%s]: %s",
            request.method,
            request.url.path,
            req_id,
            sanitize_log_message(str(exc)),
            exc_info=True,
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "error": "Internal Server Error",
                "detail": f"An unexpected error occurred. Reference ID: {req_id}",
            },
            headers={"X-Request-ID": req_id},
        )

    @application.get("/")
    def root() -> dict[str, object]:
        """Return basic service banner without triggering heavy model loads."""
        return {
            "service": "MEMORA Unified API",
            "phase": "phase-5-ui-services",
            "status": "running",
        }

    @application.get("/health")
    def health(request: Request) -> dict[str, object]:
        """Report safe non-secret asset readiness, retrieval state, and service flags."""
        from app.rag.cache import get_rag_cache

        summary = request.app.state.settings.safe_summary()
        retrieval = getattr(request.app.state, "retrieval", None)
        llm_provider = getattr(request.app.state, "llm_provider", None)
        domain_catalog = getattr(request.app.state, "domain_catalog", None)
        overall = "ok" if summary["required_assets_ready"] else "degraded"
        return {
            "status": overall,
            "service": "MEMORA Unified",
            "phase": "phase-5-ui-services",
            **summary,
            "retrieval_initialized": retrieval is not None,
            "retrieval": retrieval.diagnostics() if retrieval is not None else None,
            "rag_initialized": llm_provider is not None,
            "llm": llm_provider.diagnostics() if llm_provider is not None else None,
            "domain_catalog_initialized": domain_catalog is not None,
            "domain_catalog": domain_catalog.summary() if domain_catalog is not None else None,
            "rag_cache": get_rag_cache().stats(),
        }

    application.include_router(analytics_router)
    application.include_router(auth_router)
    application.include_router(company_router)
    application.include_router(documents_router)
    application.include_router(graph_router)
    application.include_router(graph_router, prefix="/company")
    application.include_router(retrieval_router)
    application.include_router(rag_router)
    application.include_router(domain_router)
    application.include_router(platform_router)

    return application


app = create_app()
