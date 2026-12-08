"""Per-client rate limiting as a pure ASGI middleware, built on the `limits` library.

Two fixed one-minute windows per client IP: a generous default for the whole API and a strict
one for endpoints that check or create credentials (brute-force protection). The health check
is exempt so that probes cannot use up a client's budget.

The default storage is in memory, so counters are per process and reset on restart; set
RATE_LIMIT_STORAGE_URL to an async+redis:// URL to share them between workers. X-Forwarded-For is
not trusted, so behind a reverse proxy every request appears to come from the proxy unless
uvicorn is started with --proxy-headers and --forwarded-allow-ips.
"""

import math
import time

from limits import RateLimitItem, parse
from limits.aio.storage import Storage
from limits.aio.strategies import FixedWindowRateLimiter
from limits.storage import storage_from_string
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import settings

AUTH_PATHS = frozenset({"/api/v1/auth/login", "/api/v1/auth/register", "/api/v1/auth/refresh"})
EXEMPT_PATHS = frozenset({"/api/v1/health"})

storage: Storage = storage_from_string(settings.RATE_LIMIT_STORAGE_URL)  # type: ignore[assignment]
_strategy = FixedWindowRateLimiter(storage)
_default_limit: RateLimitItem = parse(f"{settings.RATE_LIMIT_PER_MINUTE}/minute")
_auth_limit: RateLimitItem = parse(f"{settings.AUTH_RATE_LIMIT_PER_MINUTE}/minute")


async def reset_counters() -> None:
    """Forget every counter (used by tests)."""
    await storage.reset()


class RateLimitMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if (
            scope["type"] != "http"
            or not settings.RATE_LIMIT_ENABLED
            or path in EXEMPT_PATHS
            or scope["method"] == "OPTIONS"  # CORS preflights carry no credentials
        ):
            await self.app(scope, receive, send)
            return

        client = scope["client"][0] if scope.get("client") else "unknown"
        is_auth = path in AUTH_PATHS
        item, bucket = (_auth_limit, "auth") if is_auth else (_default_limit, "default")
        if await _strategy.hit(item, bucket, client):
            await self.app(scope, receive, send)
            return

        stats = await _strategy.get_window_stats(item, bucket, client)
        retry_after = max(1, math.ceil(stats.reset_time - time.time()))
        request_id = scope.get("state", {}).get("request_id", "")
        response = JSONResponse(
            {"detail": f"Rate limit exceeded: {item}", "request_id": request_id},
            status_code=429,
            headers={"Retry-After": str(retry_after)},
        )
        await response(scope, receive, send)
