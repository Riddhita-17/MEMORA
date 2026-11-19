"""Provider-agnostic transactional email service with safe local dev outbox."""

from __future__ import annotations

import json
import logging
import secrets
import smtplib
import socket
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.message import EmailMessage as StdEmailMessage
from pathlib import Path
from typing import Protocol
from urllib.parse import quote

from app.config import Settings

logger = logging.getLogger(__name__)


class EmailDeliveryError(RuntimeError):
    """Raised when email delivery fails without exposing secrets."""


@dataclass(frozen=True)
class OutboundEmail:
    """Structured outbound email payload."""

    to_email: str
    subject: str
    text_body: str
    category: str
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


class EmailProvider(Protocol):
    """Abstract email delivery provider interface."""

    mode: str

    def send(self, message: OutboundEmail) -> str | None:
        """Deliver an outbound email and return an opaque delivery id."""


class DevOutboxEmailProvider:
    """Write outbound emails cleanly to git-ignored local disk in non-production."""

    mode = "dev_outbox"

    def __init__(self, outbox_dir: Path, *, allow_delivery: bool = True) -> None:
        self._outbox_dir = outbox_dir
        self._allow_delivery = allow_delivery
        self._lock = threading.Lock()

    @property
    def outbox_dir(self) -> Path:
        """Return configured local development outbox directory."""
        return self._outbox_dir

    def send(self, message: OutboundEmail) -> str | None:
        if not self._allow_delivery:
            logger.warning(
                "Skipped dev_outbox email delivery category=%s in restricted environment",
                message.category,
            )
            return None

        now = datetime.now(timezone.utc)
        message_id = (
            f"{now.strftime('%Y%m%dT%H%M%SZ')}_{now.microsecond:06d}_"
            f"{message.category}_{secrets.token_hex(6)}"
        )
        payload = {
            "id": message_id,
            "category": message.category,
            "to_email": message.to_email,
            "subject": message.subject,
            "text_body": message.text_body,
            "created_at": message.created_at,
        }
        with self._lock:
            self._outbox_dir.mkdir(parents=True, exist_ok=True)
            target_path = self._outbox_dir / f"{message_id}.json"
            target_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")

        logger.info(
            "Queued local dev email message_id=%s category=%s",
            message_id,
            message.category,
        )
        return message_id


class SmtpEmailProvider:
    """Configurable SMTP provider supporting STARTTLS and direct SSL/TLS."""

    mode = "smtp"

    def __init__(
        self,
        *,
        host: str,
        port: int,
        from_email: str,
        username: str = "",
        password: str = "",
        use_tls: bool = True,
        use_ssl: bool = False,
        timeout: float = 10.0,
    ) -> None:
        self._host = (host or "").strip()
        self._port = int(port)
        self._from_email = (from_email or "").strip()
        self._username = (username or "").strip()
        self._password = password or ""
        self._use_tls = use_tls
        self._use_ssl = use_ssl or (self._port == 465)
        self._timeout = max(1.0, float(timeout))
        self.validate_configuration()

    def validate_configuration(self) -> None:
        """Validate SMTP parameters, raising EmailDeliveryError if misconfigured."""
        if not self._host:
            raise EmailDeliveryError("Invalid SMTP configuration: host must not be empty.")
        if not (1 <= self._port <= 65535):
            raise EmailDeliveryError(
                f"Invalid SMTP configuration: port must be between 1 and 65535 (got {self._port})."
            )
        if not self._from_email or "@" not in self._from_email:
            raise EmailDeliveryError(
                f"Invalid SMTP configuration: from_email must be valid (got '{self._from_email}')."
            )

    def _perform_login(self, client: smtplib.SMTP) -> None:
        """Authenticate with the SMTP server, reporting clear diagnostic errors on rejection."""
        if not (self._username and self._password):
            return
        # Google App Passwords often contain spaces for visual grouping (e.g. 'xxxx xxxx xxxx xxxx').
        # Clean whitespace and strip spaces for standard 16-char app passwords.
        password = self._password.strip()
        if ("gmail" in self._host.lower() or "google" in self._host.lower()) and " " in password:
            no_spaces = password.replace(" ", "")
            if len(no_spaces) == 16:
                password = no_spaces
        try:
            client.login(self._username, password)
        except smtplib.SMTPAuthenticationError as exc:
            code = getattr(exc, "smtp_code", 535)
            msg = getattr(exc, "smtp_error", b"").decode("utf-8", errors="replace").strip()
            raise EmailDeliveryError(
                f"SMTP Authentication Failed (code {code}): {msg or 'Invalid username or app password'}"
            ) from None
        except smtplib.SMTPServerDisconnected:
            raise EmailDeliveryError(
                f"SMTP Server Disconnected: Mail server ({self._host}) closed connection during authentication. "
                "For Gmail, verify the 16-character Google App Password (not your personal Google account password)."
            ) from None

    def send(self, message: OutboundEmail) -> str:
        """Deliver message via SMTP with STARTTLS or direct SSL, avoiding credential exposure."""
        self.validate_configuration()

        msg = StdEmailMessage()
        msg["From"] = self._from_email
        msg["To"] = message.to_email
        msg["Subject"] = message.subject
        msg.set_content(message.text_body)

        try:
            if self._use_ssl:
                with smtplib.SMTP_SSL(self._host, self._port, timeout=self._timeout) as client:
                    self._perform_login(client)
                    client.send_message(msg)
            else:
                with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as client:
                    if self._use_tls:
                        client.starttls()
                    self._perform_login(client)
                    client.send_message(msg)
        except EmailDeliveryError:
            raise
        except smtplib.SMTPConnectError as exc:
            error_detail = f"SMTPConnectError: Unable to connect to {self._host}:{self._port} ({exc})"
            logger.error("SMTP connection failed: %s", error_detail)
            raise EmailDeliveryError(error_detail) from None
        except (TimeoutError, socket.timeout):
            error_detail = f"TimeoutError: Connection to {self._host}:{self._port} timed out after {self._timeout}s."
            logger.error("SMTP connection timed out: %s", error_detail)
            raise EmailDeliveryError(error_detail) from None
        except smtplib.SMTPException as exc:
            error_detail = f"{type(exc).__name__}: {str(exc).strip()}"
            logger.error(
                "SMTP delivery failed category=%s host=%s port=%s: %s",
                message.category,
                self._host,
                self._port,
                error_detail,
            )
            raise EmailDeliveryError(error_detail) from None
        except Exception as exc:
            error_detail = f"{type(exc).__name__}: {str(exc).strip()}"
            logger.error(
                "SMTP unexpected error category=%s host=%s port=%s: %s",
                message.category,
                self._host,
                self._port,
                error_detail,
            )
            raise EmailDeliveryError(error_detail) from None

        message_id = f"smtp_{message.category}_{secrets.token_hex(6)}"
        logger.info(
            "Sent SMTP email message_id=%s category=%s",
            message_id,
            message.category,
        )
        return message_id

    def test_connection(self) -> dict[str, Any]:
        """Test SMTP server connectivity and authentication without sending a message."""
        self.validate_configuration()
        try:
            if self._use_ssl:
                with smtplib.SMTP_SSL(self._host, self._port, timeout=self._timeout) as client:
                    self._perform_login(client)
            else:
                with smtplib.SMTP(self._host, self._port, timeout=self._timeout) as client:
                    if self._use_tls:
                        client.starttls()
                    self._perform_login(client)
            return {
                "ok": True,
                "message": f"Successfully connected and authenticated with {self._host}:{self._port}.",
            }
        except EmailDeliveryError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {str(exc).strip()}"}


class EmailService:
    """High-level transactional account email dispatcher with non-blocking delivery."""

    def __init__(
        self,
        *,
        settings: Settings,
        provider: EmailProvider,
        max_workers: int = 2,
    ) -> None:
        self._settings = settings
        self._provider = provider
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers,
            thread_name_prefix="memora-email-",
        )
        self._disposed = False

    @property
    def provider(self) -> EmailProvider:
        """Expose configured provider for internal lifecycle and tests."""
        return self._provider

    def dispose(self) -> None:
        """Shut down the email worker threadpool cleanly."""
        if not self._disposed:
            self._disposed = True
            self._executor.shutdown(wait=False)

    def test_connection(self) -> dict[str, Any]:
        """Test active email provider connectivity and authentication."""
        if hasattr(self._provider, "test_connection"):
            return self._provider.test_connection()
        return {
            "ok": True,
            "mode": self._provider.mode,
            "message": f"Active provider is '{self._provider.mode}' (writing locally to disk).",
        }

    def _frontend_link(self, path: str, token: str) -> str:
        base = self._settings.frontend_base_url.rstrip("/")
        clean_path = path if path.startswith("/") else f"/{path}"
        return f"{base}{clean_path}?token={quote(token, safe='')}"

    def _safe_send_sync(self, message: OutboundEmail) -> str | None:
        try:
            return self._provider.send(message)
        except EmailDeliveryError as exc:
            logger.error(
                "Account email delivery failed category=%s provider=%s: %s",
                message.category,
                self._provider.mode,
                exc,
            )
            return None
        except Exception as exc:
            logger.error(
                "Account email delivery failed category=%s provider=%s error=%s",
                message.category,
                self._provider.mode,
                type(exc).__name__,
            )
            return None

    def _dispatch(self, message: OutboundEmail, background: bool = False) -> str | None:
        # Development outbox writes to local disk instantaneously; run synchronously
        if self._provider.mode == "dev_outbox" or not background:
            return self._safe_send_sync(message)

        # SMTP network requests offload to background threadpool
        if not self._disposed:
            self._executor.submit(self._safe_send_sync, message)
            return None
        return self._safe_send_sync(message)

    def send_verification_email(
        self,
        *,
        to_email: str,
        name: str,
        token: str,
        background: bool = True,
    ) -> str | None:
        """Send an account verification link without logging tokens or emails."""
        link = self._frontend_link("/verify-email", token)
        body = (
            f"Hello {name},\n\n"
            "Verify your MEMORA account email address by opening the link below:\n"
            f"{link}\n\n"
            f"This link expires in {self._settings.email_verify_ttl_hours} hours and can only be used once.\n"
            "If you did not create this account, you can safely ignore this message.\n"
        )
        return self._dispatch(
            OutboundEmail(
                to_email=to_email,
                subject="Verify your MEMORA email address",
                text_body=body,
                category="email_verification",
            ),
            background=background,
        )

    def send_password_reset_email(
        self,
        *,
        to_email: str,
        name: str,
        token: str,
        background: bool = True,
    ) -> str | None:
        """Send a single-use password reset link without logging tokens or emails."""
        link = self._frontend_link("/reset-password", token)
        body = (
            f"Hello {name},\n\n"
            "Reset your MEMORA account password using the single-use link below:\n"
            f"{link}\n\n"
            f"This link expires in {self._settings.password_reset_ttl_minutes} minutes.\n"
            "If you did not request a password reset, you can safely ignore this message.\n"
        )
        return self._dispatch(
            OutboundEmail(
                to_email=to_email,
                subject="Reset your MEMORA password",
                text_body=body,
                category="password_reset",
            ),
            background=background,
        )

    def send_invitation_email(
        self,
        *,
        to_email: str,
        company_name: str,
        role: str,
        token: str,
        background: bool = True,
    ) -> str | None:
        """Send a single-use workspace invitation link without logging tokens or emails."""
        link = self._frontend_link("/accept-invite", token)
        body = (
            f"You have been invited to join {company_name} on MEMORA as {role}.\n\n"
            "Accept your invitation by opening the link below:\n"
            f"{link}\n\n"
            f"This invitation expires in {self._settings.invite_ttl_hours} hours and can only be used once.\n"
        )
        return self._dispatch(
            OutboundEmail(
                to_email=to_email,
                subject=f"Invitation to join {company_name} on MEMORA",
                text_body=body,
                category="workspace_invitation",
            ),
            background=background,
        )


def build_email_service(settings: Settings) -> EmailService:
    """Build EmailService from Settings, keeping dev_outbox disabled in production."""
    if settings.email_mode == "smtp":
        provider: EmailProvider = SmtpEmailProvider(
            host=settings.smtp_host,
            port=settings.smtp_port,
            from_email=settings.email_from,
            username=settings.smtp_username,
            password=settings.smtp_password,
            use_tls=settings.smtp_use_tls,
            use_ssl=settings.smtp_use_ssl,
        )
    else:
        provider = DevOutboxEmailProvider(
            settings.email_dev_dir,
            allow_delivery=not settings.is_production,
        )
    return EmailService(settings=settings, provider=provider)
    return EmailService(settings=settings, provider=provider)
