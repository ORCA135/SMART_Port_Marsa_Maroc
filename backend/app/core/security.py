"""Write protection (admin token) and per-client rate limiting.

Policy, active when ``Settings.protect_writes`` is true (default: production only):

* Reading the API (GET / HEAD / OPTIONS) is public.
* Every write (POST / PUT / PATCH / DELETE) requires ``Authorization: Bearer <ADMIN_TOKEN>``,
  except the Digital Twin playback controls. Those only drive in-memory replay sessions
  (bounded by ``PlaybackManager.max_sessions``) and change no stored data.
* Tokens are compared in constant time. ``ADMIN_TOKEN_PREVIOUS`` is also accepted, so a
  token can be rotated without locking the operator out (see docs/deployment).
* A token value is never logged, echoed or stored; only the outcome is logged.

Rate limits (default: production only) use an in-memory sliding window per client IP. This is
correct for the single-instance deployment this platform requires: Digital Twin sessions are
in memory as well. Behind a load balancer the client IP is read from ``X-Forwarded-For``
using ``TRUSTED_PROXY_HOPS`` (rightmost entries only, so the client cannot spoof it).
"""

from __future__ import annotations

import hmac
import logging
import re
import threading
import time
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import Request, Response, status
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.errors import error_body

logger = logging.getLogger("app.security")

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MAX_TRACKED_CLIENTS = 10_000


class SlidingWindowLimiter:
    """At most ``limit`` events per ``window_s`` seconds for each key (thread-safe)."""

    def __init__(self, window_s: float = 60.0, clock: Callable[[], float] = time.monotonic) -> None:
        self.window_s = window_s
        self.clock = clock
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, now: float) -> deque[float]:
        events = self._events.setdefault(key, deque())
        while events and now - events[0] >= self.window_s:
            events.popleft()
        return events

    def hit(self, key: str, limit: int) -> float | None:
        """Record one event. Returns None if allowed, else the seconds until a slot frees up."""
        with self._lock:
            now = self.clock()
            if len(self._events) > _MAX_TRACKED_CLIENTS:
                self._prune(now)
            events = self._recent(key, now)
            if len(events) >= limit:
                return max(0.0, self.window_s - (now - events[0]))
            events.append(now)
            return None

    def count(self, key: str) -> int:
        with self._lock:
            return len(self._recent(key, self.clock()))

    def add(self, key: str) -> None:
        with self._lock:
            self._recent(key, self.clock()).append(self.clock())

    def _prune(self, now: float) -> None:
        for key in [k for k, ev in self._events.items() if not ev or now - ev[-1] >= self.window_s]:
            del self._events[key]


def public_write_paths(prefix: str) -> list[tuple[str, re.Pattern[str]]]:
    """Writes that stay open: Digital Twin playback sessions (no stored data changes)."""
    base = re.escape(f"{prefix}/digital-twin/sessions")
    return [
        ("POST", re.compile(rf"^{base}/?$")),
        ("POST", re.compile(rf"^{base}/[^/]+/control/?$")),
        ("DELETE", re.compile(rf"^{base}/[^/]+/?$")),
    ]


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


def token_matches(settings: Settings, presented: str) -> bool:
    """Constant-time comparison against every accepted token (current and previous)."""
    candidate = presented.encode()
    matched = False
    for accepted in settings.accepted_admin_tokens():
        matched |= hmac.compare_digest(candidate, accepted.encode())
    return matched


def client_ip(request: Request, trusted_proxy_hops: int | None = None) -> str:
    """The caller's IP address, for rate limiting and logs.

    With ``trusted_proxy_hops = n > 0`` (behind a load balancer), the n-th address from the
    right of ``X-Forwarded-For`` is used. Proxies append to the right, so the addresses to the
    left of that one are client-supplied and could be spoofed. Without trusted hops, the direct
    peer is used.
    """
    hops = trusted_proxy_hops
    if hops is None:
        settings = getattr(getattr(request.app, "state", None), "settings", None)
        hops = getattr(settings, "trusted_proxy_hops", 0)
    if hops:
        chain = [
            p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()
        ]
        if len(chain) >= hops:
            return chain[-hops]
    return request.client.host if request.client else "unknown"


class AccessGuard:
    """Holds the limiters of one application instance and applies the policy."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.limiter = SlidingWindowLimiter()
        self.public_writes = public_write_paths(settings.api_v1_prefix)
        self.health_prefix = f"{settings.api_v1_prefix}/health"

    def is_public_write(self, method: str, path: str) -> bool:
        return any(m == method and p.match(path) for m, p in self.public_writes)

    def auth_failures_exceeded(self, ip: str) -> bool:
        limit = self.settings.rate_limit_auth_failures_per_minute
        return self.limiter.count(f"authfail:{ip}") >= limit

    def record_auth_failure(self, request: Request, reason: str) -> None:
        self.limiter.add(f"authfail:{client_ip(request, self.settings.trusted_proxy_hops)}")
        logger.warning(
            "admin_auth_failed reason=%s method=%s path=%s client=%s request_id=%s",
            reason,
            request.method,
            request.url.path,
            client_ip(request, self.settings.trusted_proxy_hops),
            getattr(request.state, "request_id", "-"),
        )

    async def __call__(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        s = self.settings
        method = request.method.upper()
        path = request.url.path
        ip = client_ip(request, s.trusted_proxy_hops)
        is_write = method in WRITE_METHODS
        guarded_write = is_write and not self.is_public_write(method, path)
        limited = s.apply_rate_limits and not path.startswith(self.health_prefix)

        # Reads (and the open twin-playback writes): one generous bucket per client.
        if limited and not guarded_write:
            refused = self._limit(request, ip, "read", s.rate_limit_reads_per_minute)
            if refused is not None:
                return refused

        if guarded_write and s.protect_writes:
            if self.auth_failures_exceeded(ip):
                return _error(
                    request,
                    status.HTTP_429_TOO_MANY_REQUESTS,
                    "too_many_auth_failures",
                    "Too many failed operator sign-ins from this client. Wait a minute.",
                    {"Retry-After": "60"},
                )
            token = bearer_token(request)
            if token is None:
                return _error(
                    request,
                    status.HTTP_401_UNAUTHORIZED,
                    "admin_token_required",
                    "This operation changes data and requires operator access "
                    "(Authorization: Bearer <admin token>). The public site is read-only.",
                    {"WWW-Authenticate": "Bearer"},
                )
            if not token_matches(s, token):
                self.record_auth_failure(request, "invalid_token")
                return _error(
                    request,
                    status.HTTP_403_FORBIDDEN,
                    "admin_token_invalid",
                    "The operator token is not valid.",
                )
            # Authenticated operator: higher write budget (a Lab batch or the demo script
            # sends dozens of runs per minute), still bounded in case the token leaks.
            if limited:
                refused = self._limit(
                    request, ip, "operator write", s.rate_limit_admin_writes_per_minute
                )
                if refused is not None:
                    return refused
        elif guarded_write and limited:
            refused = self._limit(request, ip, "write", s.rate_limit_writes_per_minute)
            if refused is not None:
                return refused
        return await call_next(request)

    def _limit(self, request: Request, ip: str, bucket: str, limit: int) -> JSONResponse | None:
        retry = self.limiter.hit(f"{bucket}:{ip}", limit)
        if retry is None:
            return None
        return _error(
            request,
            status.HTTP_429_TOO_MANY_REQUESTS,
            "rate_limited",
            f"Too many {bucket} requests from this client: at most {limit} per minute.",
            {"Retry-After": str(int(retry) + 1)},
        )


def _error(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    request_id = getattr(request.state, "request_id", "-")
    return JSONResponse(
        status_code=status_code, content=error_body(code, message, request_id), headers=headers
    )
