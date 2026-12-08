from __future__ import annotations

import math
import os
import threading
import time
from collections import defaultdict, deque

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


def _limit(name: str, default: int) -> int:
    return max(0, int(os.getenv(name, str(default))))


def _rules() -> list[tuple[str, callable, int]]:
    return [
        ("ask", lambda m, p: m == "POST" and p.rstrip("/") == "/ask", _limit("RATE_LIMIT_ASK_PER_MINUTE", 20)),
        ("upload", lambda m, p: m == "POST" and p.rstrip("/") == "/documents",
         _limit("RATE_LIMIT_UPLOAD_PER_MINUTE", 30)),
        ("search", lambda m, p: m == "GET" and p.rstrip("/") == "/search", _limit("RATE_LIMIT_SEARCH_PER_MINUTE", 60)),
        ("write", lambda m, p: m in ("PATCH", "DELETE") or (m == "POST" and "reprocess" in p),
         _limit("RATE_LIMIT_WRITE_PER_MINUTE", 60)),
    ]


class RateLimiter:
    WINDOW = 60.0

    def __init__(self, rules=None, trust_proxy: bool | None = None):
        self.rules = rules if rules is not None else _rules()
        self.trust_proxy = _flag("RATE_LIMIT_TRUST_PROXY", "false") if trust_proxy is None else trust_proxy
        self._hits: dict[tuple[str, str], deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def client_of(self, request: Request) -> str:
        if self.trust_proxy:
            forwarded = request.headers.get("x-forwarded-for", "")
            if forwarded:
                return forwarded.split(",")[0].strip()
        return request.client.host if request.client else "unknown"

    def check(self, client: str, method: str, path: str, now: float | None = None) -> tuple[str, int, float] | None:
        now = time.monotonic() if now is None else now
        for group, matches, limit in self.rules:
            if not matches(method, path):
                continue
            if limit <= 0:
                return None
            with self._lock:
                hits = self._hits[(client, group)]
                while hits and now - hits[0] >= self.WINDOW:
                    hits.popleft()
                if len(hits) >= limit:
                    return group, limit, self.WINDOW - (now - hits[0])
                hits.append(now)
            return None
        return None


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limiter: RateLimiter | None = None):
        super().__init__(app)
        self.limiter = limiter or RateLimiter()

    async def dispatch(self, request: Request, call_next):
        blocked = self.limiter.check(self.limiter.client_of(request), request.method, request.url.path)
        if blocked:
            group, limit, wait = blocked
            retry = max(1, math.ceil(wait))
            return JSONResponse(
                status_code=429,
                headers={"Retry-After": str(retry)},
                content={"detail": f"Too many requests: at most {limit} per minute for {group}. "
                                   f"Try again in {retry} s."},
            )
        return await call_next(request)


def rate_limiting_enabled() -> bool:
    return _flag("RATE_LIMIT_ENABLED", "true")
