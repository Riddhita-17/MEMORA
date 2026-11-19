"""Structured logging, request correlation IDs, and secret sanitization for MEMORA."""

from __future__ import annotations

import contextvars
import json
import logging
import re
import sys
import time
import uuid
from typing import Any

# Request correlation ID context variable
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

# Allowed characters for incoming X-Request-ID: alphanumeric, dashes, underscores (1 to 64 chars)
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")

# Patterns matching sensitive data for log sanitization
_SECRET_PATTERNS = [
    # Passwords in JSON, form-data, query or key-value strings
    (
        re.compile(
            r'(["\']?(?:password|old_password|new_password|current_password)["\']?\s*[:=]\s*["\']?)([^\s"\'&,]+)(["\']?)',
            re.IGNORECASE,
        ),
        r"\1[REDACTED]\3",
    ),
    # Secret keys and bearer/session tokens
    (
        re.compile(
            r'(["\']?(?:secret|secret_key|api_key|token|access_token|refresh_token|csrf_token)["\']?\s*[:=]\s*["\']?)([^\s"\'&,]+)(["\']?)',
            re.IGNORECASE,
        ),
        r"\1[REDACTED]\3",
    ),
    # SMTP password
    (re.compile(r'(MEMORA_SMTP_PASSWORD\s*=\s*)([^\s]+)', re.IGNORECASE), r"\1[REDACTED]"),
    # Cookie header values for session and csrf
    (re.compile(r'(memora_session=)[^;]+', re.IGNORECASE), r"\1[REDACTED]"),
    (re.compile(r'(memora_csrf=)[^;]+', re.IGNORECASE), r"\1[REDACTED]"),
    # Bearer tokens in headers
    (re.compile(r'(Bearer\s+)[A-Za-z0-9_\-\.]+', re.IGNORECASE), r"\1[REDACTED]"),
]


def validate_or_generate_request_id(incoming_id: str | None) -> str:
    """Validate incoming request ID against log injection, or generate a secure UUID4 hex string.

    Prevents CRLF injection, control characters, special JSON breakouts, and excessive lengths.
    """
    if incoming_id and isinstance(incoming_id, str):
        cleaned = incoming_id.strip()
        if _SAFE_REQUEST_ID_RE.match(cleaned):
            return cleaned
    return uuid.uuid4().hex


def sanitize_log_message(message: str) -> str:
    """Mask known credentials, tokens, passwords, and secrets in log messages and traces."""
    if not message or not isinstance(message, str):
        return message
    sanitized = message
    for pattern, replacement in _SECRET_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class RequestIdFilter(logging.Filter):
    """Inject active request correlation ID into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = request_id_var.get("-")
        return True


class JsonLogFormatter(logging.Formatter):
    """Format log records into single-line structured JSON objects for production."""

    def format(self, record: logging.LogRecord) -> str:
        record_dict: dict[str, Any] = {
            "timestamp": self.formatTime(record, self.datefmt),
            "level": record.levelname,
            "logger": record.name,
            "message": sanitize_log_message(record.getMessage()),
            "request_id": getattr(record, "request_id", "-"),
        }

        if record.exc_info:
            raw_trace = self.formatException(record.exc_info)
            record_dict["exception"] = sanitize_log_message(raw_trace)

        if record.stack_info:
            record_dict["stack"] = sanitize_log_message(self.formatStack(record.stack_info))

        return json.dumps(record_dict, ensure_ascii=False)


class DevelopmentLogFormatter(logging.Formatter):
    """Human-readable log formatter for local development with request ID correlation."""

    def format(self, record: logging.LogRecord) -> str:
        req_id = getattr(record, "request_id", "-")
        prefix = f"[{req_id}] " if req_id != "-" else ""
        original_msg = record.msg
        try:
            record.msg = sanitize_log_message(str(record.msg))
            formatted = super().format(record)
        finally:
            record.msg = original_msg

        if req_id != "-" and f"[{req_id}]" not in formatted:
            formatted = f"{prefix}{formatted}"

        return formatted


def configure_logging(
    *,
    is_production: bool = False,
    log_format: str = "text",
    log_level: int = logging.INFO,
) -> None:
    """Configure root and application loggers with structured or readable formatting."""
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)

    # Clear existing handlers to prevent duplicate output (preserving test capture handlers)
    for handler in list(root_logger.handlers):
        if "pytest" in type(handler).__module__ or "_pytest" in type(handler).__module__:
            continue
        root_logger.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    handler.setLevel(log_level)
    handler.addFilter(RequestIdFilter())

    use_json = is_production or log_format.lower() == "json"
    if use_json:
        formatter = JsonLogFormatter()
    else:
        formatter = DevelopmentLogFormatter(
            fmt="%(asctime)s [%(levelname)s] [%(name)s] [%(request_id)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )

    handler.setFormatter(formatter)
    root_logger.addHandler(handler)
