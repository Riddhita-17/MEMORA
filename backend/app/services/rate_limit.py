"""Rate limiting interfaces, bounded in-memory storage, Redis backend, and proxy safety."""

from __future__ import annotations

import math
import re
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

_IPV4_RE = re.compile(r"^(?:[0-9]{1,3}\.){3}[0-9]{1,3}$")


def resolve_client_ip(
    client_host: str | None,
    x_forwarded_for: str | None = None,
    trusted_proxies: set[str] | list[str] | None = None,
) -> str:
    """Resolve genuine client IP safely against reverse proxy spoofing.

    If the immediate connecting host is in trusted_proxies, X-Forwarded-For is parsed
    to locate the originating client IP. If connecting host is NOT trusted,
    client-supplied X-Forwarded-For is completely ignored to prevent IP spoofing.
    """
    direct_ip = (client_host or "").strip() or "unknown"
    if not trusted_proxies:
        return direct_ip

    trusted_set = set(trusted_proxies)
    if direct_ip not in trusted_set:
        # Untrusted client: ignore any forwarded header
        return direct_ip

    if not x_forwarded_for or not isinstance(x_forwarded_for, str):
        return direct_ip

    # Parse X-Forwarded-For hops (client, proxy1, proxy2...)
    hops = [ip.strip() for ip in x_forwarded_for.split(",") if ip.strip()]
    if not hops:
        return direct_ip

    # Walk from right to left to find the first untrusted IP
    for hop in reversed(hops):
        if hop not in trusted_set:
            return hop

    # If all hops are trusted proxies, the earliest hop is the client
    return hops[0]


@dataclass
class _AttemptBucket:
    failures: deque[float] = field(default_factory=deque)
    blocked_until: float = 0.0


class BaseRateLimitBackend(ABC):
    """Abstract interface for rate limiter storage backends."""

    @abstractmethod
    def check_login_cooldown(
        self,
        *,
        acct_key: str,
        ip_key: str,
        now: float,
    ) -> int | None:
        """Return remaining cooldown seconds if throttled, else None."""

    @abstractmethod
    def record_login_failure(
        self,
        *,
        acct_key: str,
        ip_key: str,
        max_acct: int,
        max_ip: int,
        cooldown_seconds: int,
        window_seconds: int,
        now: float,
    ) -> int | None:
        """Record a login failure and return cooldown seconds if armed."""

    @abstractmethod
    def clear_login_success(self, *, acct_key: str) -> None:
        """Clear login failure tracking for a successful account."""

    @abstractmethod
    def consume_action(
        self,
        *,
        keys: tuple[str, ...],
        max_requests: int,
        window_seconds: int,
        now: float,
    ) -> int | None:
        """Consume an action token; return retry-after seconds if throttled."""

    @abstractmethod
    def cleanup_expired(self, now: float) -> int:
        """Prune expired buckets and return count of pruned entries."""

    @abstractmethod
    def bucket_count(self) -> int:
        """Return total active buckets."""


class InMemoryRateLimitBackend(BaseRateLimitBackend):
    """Thread-safe bounded in-memory rate limiting backend."""

    def __init__(self, *, max_buckets: int = 10000) -> None:
        self.max_buckets = max(1, int(max_buckets))
        self._lock = threading.Lock()
        self._login_buckets: dict[str, _AttemptBucket] = {}
        self._action_buckets: dict[str, deque[float]] = {}

    def _enforce_bounds_locked(self) -> None:
        """Ensure total buckets do not exceed max_buckets by evicting oldest."""
        total = len(self._login_buckets) + len(self._action_buckets)
        if total <= self.max_buckets:
            return

        # Evict inactive login buckets first
        for key in list(self._login_buckets.keys()):
            bucket = self._login_buckets[key]
            if not bucket.failures and bucket.blocked_until == 0.0:
                del self._login_buckets[key]
                total -= 1
                if total <= self.max_buckets:
                    return

        # If still over limit, evict from action buckets
        while total > self.max_buckets and self._action_buckets:
            oldest_key = next(iter(self._action_buckets))
            del self._action_buckets[oldest_key]
            total -= 1

        # If still over limit, evict from login buckets
        while total > self.max_buckets and self._login_buckets:
            oldest_key = next(iter(self._login_buckets))
            del self._login_buckets[oldest_key]
            total -= 1

    def _prune_login_bucket(self, bucket: _AttemptBucket, now: float, window_seconds: int = 300) -> None:
        if bucket.blocked_until and now >= bucket.blocked_until:
            bucket.blocked_until = 0.0
            bucket.failures.clear()
        cutoff = now - window_seconds
        while bucket.failures and bucket.failures[0] <= cutoff:
            bucket.failures.popleft()

    def check_login_cooldown(
        self,
        *,
        acct_key: str,
        ip_key: str,
        now: float,
    ) -> int | None:
        with self._lock:
            remaining_waits: list[int] = []
            for key in (acct_key, ip_key):
                bucket = self._login_buckets.get(key)
                if bucket is None:
                    continue
                self._prune_login_bucket(bucket, now)
                if bucket.blocked_until > now:
                    remaining_waits.append(max(1, math.ceil(bucket.blocked_until - now)))
            return max(remaining_waits) if remaining_waits else None

    def record_login_failure(
        self,
        *,
        acct_key: str,
        ip_key: str,
        max_acct: int,
        max_ip: int,
        cooldown_seconds: int,
        window_seconds: int,
        now: float,
    ) -> int | None:
        with self._lock:
            cooldowns: list[int] = []
            for key, limit in ((acct_key, max_acct), (ip_key, max_ip)):
                bucket = self._login_buckets.setdefault(key, _AttemptBucket())
                self._prune_login_bucket(bucket, now, window_seconds)
                bucket.failures.append(now)
                if len(bucket.failures) >= limit:
                    bucket.blocked_until = now + cooldown_seconds
                    cooldowns.append(cooldown_seconds)
            self._enforce_bounds_locked()
            return max(cooldowns) if cooldowns else None

    def clear_login_success(self, *, acct_key: str) -> None:
        with self._lock:
            self._login_buckets.pop(acct_key, None)

    def consume_action(
        self,
        *,
        keys: tuple[str, ...],
        max_requests: int,
        window_seconds: int,
        now: float,
    ) -> int | None:
        with self._lock:
            cutoff = now - window_seconds
            for key in keys:
                bucket = self._action_buckets.setdefault(key, deque())
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if len(bucket) >= max_requests:
                    wait = max(1, int(bucket[0] + window_seconds - now + 0.999))
                    return wait
            for key in keys:
                self._action_buckets.setdefault(key, deque()).append(now)
            self._enforce_bounds_locked()
            return None

    def cleanup_expired(self, now: float) -> int:
        with self._lock:
            pruned = 0
            for key in list(self._login_buckets.keys()):
                bucket = self._login_buckets[key]
                self._prune_login_bucket(bucket, now)
                if not bucket.failures and bucket.blocked_until <= now:
                    del self._login_buckets[key]
                    pruned += 1

            for key in list(self._action_buckets.keys()):
                bucket = self._action_buckets[key]
                while bucket and bucket[0] <= (now - 3600):
                    bucket.popleft()
                if not bucket:
                    del self._action_buckets[key]
                    pruned += 1

            return pruned

    def bucket_count(self) -> int:
        with self._lock:
            return len(self._login_buckets) + len(self._action_buckets)


class RedisRateLimitBackend(BaseRateLimitBackend):
    """Shared Redis-backed sliding window rate limiter for multi-worker production.

    Uses Redis sorted sets for sliding window timestamps and keys with TTL for cooldowns.
    """

    def __init__(self, redis_url: str) -> None:
        self.redis_url = redis_url
        try:
            import redis  # type: ignore[import-untyped]
        except ImportError as exc:
            raise RuntimeError(
                "Redis rate limit backend was requested (MEMORA_RATE_LIMIT_BACKEND='redis'), "
                "but the 'redis' python package is not installed. Install with 'pip install redis'."
            ) from exc

        try:
            self._client = redis.Redis.from_url(redis_url, decode_responses=True)
            self._client.ping()
        except Exception as exc:
            raise RuntimeError(
                f"Redis rate limit backend failed to connect to '{redis_url}': {exc}"
            ) from exc

    def check_login_cooldown(
        self,
        *,
        acct_key: str,
        ip_key: str,
        now: float,
    ) -> int | None:
        pipe = self._client.pipeline()
        pipe.get(f"block:{acct_key}")
        pipe.get(f"block:{ip_key}")
        res = pipe.execute()
        waits = []
        for val in res:
            if val is not None:
                try:
                    exp = float(val)
                    if exp > now:
                        waits.append(max(1, math.ceil(exp - now)))
                except (ValueError, TypeError):
                    continue
        return max(waits) if waits else None

    def record_login_failure(
        self,
        *,
        acct_key: str,
        ip_key: str,
        max_acct: int,
        max_ip: int,
        cooldown_seconds: int,
        window_seconds: int,
        now: float,
    ) -> int | None:
        cooldowns: list[int] = []
        for key, limit in ((acct_key, max_acct), (ip_key, max_ip)):
            zkey = f"fail:{key}"
            pipe = self._client.pipeline()
            pipe.zremrangebyscore(zkey, 0, now - window_seconds)
            pipe.zadd(zkey, {f"{now}_{time.perf_counter()}": now})
            pipe.zcard(zkey)
            pipe.expire(zkey, window_seconds + cooldown_seconds)
            _, _, count, _ = pipe.execute()
            if count >= limit:
                block_exp = now + cooldown_seconds
                self._client.set(f"block:{key}", str(block_exp), ex=cooldown_seconds)
                cooldowns.append(cooldown_seconds)
        return max(cooldowns) if cooldowns else None

    def clear_login_success(self, *, acct_key: str) -> None:
        pipe = self._client.pipeline()
        pipe.delete(f"fail:{acct_key}")
        pipe.delete(f"block:{acct_key}")
        pipe.execute()

    def consume_action(
        self,
        *,
        keys: tuple[str, ...],
        max_requests: int,
        window_seconds: int,
        now: float,
    ) -> int | None:
        for key in keys:
            zkey = f"act:{key}"
            pipe = self._client.pipeline()
            pipe.zremrangebyscore(zkey, 0, now - window_seconds)
            pipe.zcard(zkey)
            pipe.zrange(zkey, 0, 0, withscores=True)
            _, count, oldest = pipe.execute()
            if count >= max_requests:
                oldest_score = oldest[0][1] if oldest else now - window_seconds
                wait = max(1, int(oldest_score + window_seconds - now + 0.999))
                return wait

        pipe = self._client.pipeline()
        for key in keys:
            zkey = f"act:{key}"
            pipe.zadd(zkey, {f"{now}_{time.perf_counter()}": now})
            pipe.expire(zkey, window_seconds + 60)
        pipe.execute()
        return None

    def cleanup_expired(self, now: float) -> int:
        # Redis handles TTL expiration natively
        return 0

    def bucket_count(self) -> int:
        return 0


class LoginRateLimiter:
    """Protect /auth/login against repeated failures without permanent account lockout."""

    def __init__(
        self,
        *,
        max_attempts: int = 5,
        window_seconds: int = 300,
        cooldown_seconds: int = 60,
        ip_max_attempts: int | None = None,
        time_fn: Callable[[], float] = time.monotonic,
        backend: BaseRateLimitBackend | None = None,
    ) -> None:
        self.max_attempts = max(1, int(max_attempts))
        self.window_seconds = max(1, int(window_seconds))
        self.cooldown_seconds = max(1, int(cooldown_seconds))
        self.ip_max_attempts = (
            max(self.max_attempts, int(ip_max_attempts))
            if ip_max_attempts is not None
            else max(self.max_attempts * 3, 15)
        )
        self._time_fn = time_fn
        self.backend = backend or InMemoryRateLimitBackend()

    @staticmethod
    def _keys(email: str, client_ip: str) -> tuple[str, str]:
        norm_ip = (client_ip or "unknown").strip() or "unknown"
        norm_email = (email or "").strip().lower() or "_"
        return f"acct:{norm_email}|{norm_ip}", f"ip:{norm_ip}"

    def check_allowed(self, *, email: str, client_ip: str) -> int | None:
        """Return remaining cooldown seconds if throttled, else None."""
        acct_key, ip_key = self._keys(email, client_ip)
        now = self._time_fn()
        return self.backend.check_login_cooldown(
            acct_key=acct_key,
            ip_key=ip_key,
            now=now,
        )

    def record_failure(self, *, email: str, client_ip: str) -> int | None:
        """Record a failed login attempt and arm cooldown if threshold is reached."""
        acct_key, ip_key = self._keys(email, client_ip)
        now = self._time_fn()
        return self.backend.record_login_failure(
            acct_key=acct_key,
            ip_key=ip_key,
            max_acct=self.max_attempts,
            max_ip=self.ip_max_attempts,
            cooldown_seconds=self.cooldown_seconds,
            window_seconds=self.window_seconds,
            now=now,
        )

    def clear_success(self, *, email: str, client_ip: str) -> None:
        """Reset failure tracking for the authenticated account + IP pair."""
        acct_key, _ip_key = self._keys(email, client_ip)
        self.backend.clear_login_success(acct_key=acct_key)

    def cleanup_expired(self) -> int:
        """Prune expired buckets and return count."""
        return self.backend.cleanup_expired(self._time_fn())


class ActionRateLimiter:
    """Thread-safe sliding-window rate limiter for verification/reset email triggers."""

    def __init__(
        self,
        *,
        max_requests: int = 5,
        window_seconds: int = 300,
        time_fn: Callable[[], float] | None = None,
        backend: BaseRateLimitBackend | None = None,
    ) -> None:
        self._max_requests = max(1, max_requests)
        self._window_seconds = max(10, window_seconds)
        self._time_fn = time_fn or time.monotonic
        self.backend = backend or InMemoryRateLimitBackend()

    def consume(self, *, action: str, email: str, client_ip: str) -> int | None:
        """Record a request and return Retry-After seconds if rate-limited."""
        now = self._time_fn()
        ip_key = f"{action}:ip:{client_ip or 'unknown'}"
        email_key = f"{action}:email:{email.strip().lower()}"
        keys = (ip_key, email_key) if email else (ip_key,)
        return self.backend.consume_action(
            keys=keys,
            max_requests=self._max_requests,
            window_seconds=self._window_seconds,
            now=now,
        )

    def cleanup_expired(self) -> int:
        """Prune expired buckets and return count."""
        return self.backend.cleanup_expired(self._time_fn())


def build_rate_limit_backend(
    backend_type: str = "in_memory",
    redis_url: str = "redis://localhost:6379/0",
    max_buckets: int = 10000,
) -> BaseRateLimitBackend:
    """Build the configured rate limiting storage backend."""
    normalized = (backend_type or "in_memory").strip().lower()
    if normalized == "redis":
        return RedisRateLimitBackend(redis_url=redis_url)
    return InMemoryRateLimitBackend(max_buckets=max_buckets)
