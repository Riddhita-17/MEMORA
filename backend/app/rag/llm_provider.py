"""Groq LLM provider with lazy configuration, retries, and graceful unavailability handling."""

from __future__ import annotations

import logging
import random
import re
import time
from typing import Any, Callable, Iterator

from fastapi import FastAPI, Request
from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    InternalServerError,
    RateLimitError,
)

from app.config import Settings, _is_real_secret

logger = logging.getLogger(__name__)


class GroqUnavailableError(RuntimeError):
    """Raised cleanly when Groq cannot synthesize or verify a response."""

    def __init__(
        self,
        message: str,
        *,
        category: str = "unavailable",
        retry_after: float | None = None,
        rate_limit_type: str | None = None,
    ) -> None:
        super().__init__(message)
        self.category = category
        self.retry_after = retry_after
        self.rate_limit_type = rate_limit_type


_MAX_RATE_LIMIT_WAIT_SECONDS = 5.0


def _parse_time_string(val: Any) -> float | None:
    """Parse time representations like '134ms', '2m52.8s', '1.5s', or numeric floats into seconds."""
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        pass

    ms_match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*ms", s, re.IGNORECASE)
    if ms_match:
        return float(ms_match.group(1)) / 1000.0

    sec_match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*s", s, re.IGNORECASE)
    if sec_match:
        return float(sec_match.group(1))

    m_s_match = re.fullmatch(
        r"(?:(\d+(?:\.\d+)?)\s*m)?\s*(?:(\d+(?:\.\d+)?)\s*s)?",
        s,
        re.IGNORECASE,
    )
    if m_s_match:
        minutes = float(m_s_match.group(1) or 0)
        seconds = float(m_s_match.group(2) or 0)
        total = minutes * 60.0 + seconds
        if total > 0:
            return total

    return None


def _parse_rate_limit_wait(exc: RateLimitError) -> tuple[bool, float | None, str]:
    """
    Inspect Groq 429 metadata cleanly to distinguish short waits from long/TPD/RPM/TPM limits.

    Returns (fast_fail, wait_seconds_with_jitter, category).
    Categories: 'quota_exhausted', 'rate_limit_tpm', 'rate_limit_rpm', or 'rate_limit'.
    """
    message = str(exc).lower()

    # 1. Hard daily/quota exhaustion limits: fast fail immediately without burning retry attempts
    if any(marker in message for marker in ("tokens per day", "daily limit", " tpd ", "requests per day", " rpd ", "quota")):
        return True, None, "quota_exhausted"

    # Identify category hints from error message
    category = "rate_limit"
    if any(marker in message for marker in ("tokens per minute", " tpm ")):
        category = "rate_limit_tpm"
    elif any(marker in message for marker in ("requests per minute", " rpm ")):
        category = "rate_limit_rpm"

    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return False, None, category

    # Inspect headers in priority order
    raw_retry_after = headers.get("retry-after") or headers.get("retry-after-ms")
    raw_reset_tokens = headers.get("x-ratelimit-reset-tokens")
    raw_reset_requests = headers.get("x-ratelimit-reset-requests")

    parsed_wait: float | None = None
    if raw_retry_after is not None:
        parsed_wait = _parse_time_string(raw_retry_after)
    elif raw_reset_tokens is not None:
        parsed_wait = _parse_time_string(raw_reset_tokens)
        if category == "rate_limit":
            category = "rate_limit_tpm"
    elif raw_reset_requests is not None:
        parsed_wait = _parse_time_string(raw_reset_requests)
        if category == "rate_limit":
            category = "rate_limit_rpm"

    if parsed_wait is None:
        return False, None, category

    if parsed_wait > _MAX_RATE_LIMIT_WAIT_SECONDS:
        # Fast fail if wait exceeds bounded threshold (avoid hanging user requests)
        return True, parsed_wait, category

    # Bounded wait between 0.1s and 4.0s
    bounded_wait = round(min(max(parsed_wait, 0.1), 4.0), 2)
    return False, bounded_wait, category


class GroqLLMProvider:
    """Lazy, retry-capable Groq Chat Completions callable preserving secret safety."""

    def __init__(
        self,
        *,
        api_key: str = "",
        model: str = "qwen/qwen3.8-27b",
        client: Any | None = None,
        max_attempts: int = 3,
        temperature: float = 0.1,
        max_tokens: int = 850,
        timeout: float = 20.0,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = (api_key or "").strip()
        self._configured = _is_real_secret(self._api_key)
        self.model = (model or "qwen/qwen3.8-27b").strip() or "qwen/qwen3.8-27b"
        self._client = client
        self.max_attempts = max(1, int(max_attempts))
        self.temperature = float(temperature)
        self.max_tokens = max(64, int(max_tokens))
        self.timeout = max(2.0, float(timeout))
        self._sleep_fn = sleep_fn

    def __repr__(self) -> str:
        return (
            f"GroqLLMProvider(model={self.model!r}, "
            f"configured={self._configured}, available={self.available})"
        )

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        client: Any | None = None,
    ) -> "GroqLLMProvider":
        """Construct provider lazily from Settings without failing when key is missing."""
        return cls(
            api_key=settings.groq_api_key,
            model=settings.groq_model,
            client=client,
        )

    @property
    def configured(self) -> bool:
        """Whether a non-placeholder Groq API key was supplied."""
        return self._configured

    @property
    def available(self) -> bool:
        """Whether Groq synthesis is currently callable (configured or client-injected)."""
        return self._client is not None or self._configured

    def _ensure_client(self) -> Any:
        if self._client is not None:
            return self._client
        if not self._configured:
            raise GroqUnavailableError(
                "Groq API key is not configured.",
                category="not_configured",
            )
        self._client = Groq(
            api_key=self._api_key,
            timeout=self.timeout,
            max_retries=0,
        )
        return self._client

    def diagnostics(self) -> dict[str, Any]:
        """Return safe non-secret diagnostics for /health and retrieval/RAG status."""
        return {
            "provider": "groq",
            "configured": self._configured,
            "available": self.available,
            "model": self.model,
        }

    def generate(
        self,
        prompt: str,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> str:
        """Call Groq chat completions with bounded timeout and retry handling."""
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt cannot be empty.")

        client = self._ensure_client()
        eff_max_tokens = self.max_tokens if max_tokens is None else max(64, int(max_tokens))
        eff_temp = self.temperature if temperature is None else float(temperature)
        request_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
            "temperature": eff_temp,
            "max_tokens": eff_max_tokens,
        }
        if self.model.startswith("openai/gpt-oss"):
            request_kwargs["reasoning_effort"] = "low"

        for attempt in range(self.max_attempts):
            try:
                response = client.chat.completions.create(**request_kwargs)
                choices = getattr(response, "choices", None) or []
                content = (
                    getattr(getattr(choices[0], "message", None), "content", None)
                    if choices
                    else None
                )
                if not content or not str(content).strip():
                    raise GroqUnavailableError(
                        "Groq returned an empty response.",
                        category="empty_response",
                    )
                return str(content).strip()
            except AuthenticationError as exc:
                logger.warning("Groq authentication failed (%s).", type(exc).__name__)
                raise GroqUnavailableError(
                    "Groq authentication failed. Verify GROQ_API_KEY configuration.",
                    category="authentication_error",
                ) from exc
            except RateLimitError as exc:
                fast_fail, retry_wait, rate_limit_cat = _parse_rate_limit_wait(exc)
                logger.warning(
                    "Groq RateLimitError (%s) on attempt %s/%s (fast_fail=%s, wait=%s).",
                    rate_limit_cat,
                    attempt + 1,
                    self.max_attempts,
                    fast_fail,
                    retry_wait,
                )
                if fast_fail or attempt == self.max_attempts - 1:
                    raise GroqUnavailableError(
                        "Groq rate limit exceeded. Please try again shortly.",
                        category="rate_limit",
                        retry_after=retry_wait,
                        rate_limit_type=rate_limit_cat,
                    ) from exc
                wait_seconds = retry_wait if retry_wait is not None else 2 ** (attempt + 1)
                self._sleep_fn(wait_seconds)
            except (
                APIConnectionError,
                APITimeoutError,
                InternalServerError,
            ) as exc:
                err_name = type(exc).__name__
                logger.warning(
                    "Transient Groq %s on attempt %s/%s.",
                    err_name,
                    attempt + 1,
                    self.max_attempts,
                )
                if attempt == self.max_attempts - 1:
                    raise GroqUnavailableError(
                        f"Groq service unavailable ({err_name}).",
                        category=err_name.lower(),
                    ) from exc
                self._sleep_fn(2 ** (attempt + 1))
            except APIStatusError as exc:
                status_code = getattr(exc, "status_code", None)
                logger.warning(
                    "Non-retryable Groq APIStatusError (status=%s).",
                    status_code,
                )
                if status_code == 413:
                    raise GroqUnavailableError(
                        "Groq prompt exceeded model token limit (HTTP 413).",
                        category="payload_too_large",
                    ) from exc
                raise GroqUnavailableError(
                    f"Groq request failed (HTTP {status_code or 'error'}).",
                    category="service_error",
                ) from exc
            except GroqUnavailableError:
                raise
            except Exception as exc:
                err_name = type(exc).__name__
                logger.warning("Unexpected Groq failure (%s).", err_name)
                raise GroqUnavailableError(
                    f"Groq request failed ({err_name}).",
                    category="service_error",
                ) from exc

        raise GroqUnavailableError(
            "Groq request failed after retries.",
            category="retries_exhausted",
        )

    def stream_generate(
        self,
        prompt: str,
        *,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> Iterator[str]:
        """Stream Groq chat completions tokens yielding text deltas with minimal initial latency."""
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("Prompt cannot be empty.")

        client = self._ensure_client()
        eff_max_tokens = self.max_tokens if max_tokens is None else max(64, int(max_tokens))
        eff_temp = self.temperature if temperature is None else float(temperature)
        request_kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
            "temperature": eff_temp,
            "max_tokens": eff_max_tokens,
            "stream": True,
        }
        if self.model.startswith("openai/gpt-oss"):
            request_kwargs["reasoning_effort"] = "low"

        max_stream_attempts = 2
        for attempt in range(max_stream_attempts):
            try:
                stream_obj = client.chat.completions.create(**request_kwargs)
                for chunk in stream_obj:
                    choices = getattr(chunk, "choices", None) or []
                    if not choices:
                        continue
                    delta = getattr(choices[0], "delta", None)
                    delta_content = getattr(delta, "content", None) if delta is not None else None
                    if delta_content:
                        yield str(delta_content)
                return
            except AuthenticationError as exc:
                logger.warning("Groq authentication failed (%s).", type(exc).__name__)
                raise GroqUnavailableError(
                    "Groq authentication failed. Verify GROQ_API_KEY configuration.",
                    category="authentication_error",
                ) from exc
            except RateLimitError as exc:
                fast_fail, retry_wait, rate_limit_cat = _parse_rate_limit_wait(exc)
                logger.warning(
                    "Groq streaming RateLimitError (%s) on attempt %s/%s (fast_fail=%s, wait=%s).",
                    rate_limit_cat,
                    attempt + 1,
                    max_stream_attempts,
                    fast_fail,
                    retry_wait,
                )
                if (
                    fast_fail
                    or attempt == max_stream_attempts - 1
                    or retry_wait is None
                    or retry_wait > 3.0
                ):
                    raise GroqUnavailableError(
                        "Groq rate limit exceeded. Please try again shortly.",
                        category="rate_limit",
                        retry_after=retry_wait,
                        rate_limit_type=rate_limit_cat,
                    ) from exc
                self._sleep_fn(retry_wait)
            except GroqUnavailableError:
                raise
            except Exception as exc:
                err_name = type(exc).__name__
                logger.warning("Groq stream failure (%s).", err_name)
                raise GroqUnavailableError(
                    f"Groq streaming request failed ({err_name}).",
                    category="service_error",
                ) from exc

    def __call__(self, prompt: str) -> str:
        """Callable adapter compatible with Purvaja's generator and verifier."""
        return self.generate(prompt)


def ensure_app_llm_provider(application: FastAPI) -> GroqLLMProvider:
    """Initialize singleton GroqLLMProvider on app.state once per lifespan."""
    provider: GroqLLMProvider | None = getattr(application.state, "llm_provider", None)
    if provider is None:
        settings: Settings = application.state.settings
        provider = GroqLLMProvider.from_settings(settings)
        application.state.llm_provider = provider
    return provider


def get_llm_provider(request: Request) -> GroqLLMProvider:
    """FastAPI dependency returning the app-level GroqLLMProvider."""
    return ensure_app_llm_provider(request.app)
