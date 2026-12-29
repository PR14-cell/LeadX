"""Thread-safe inbound rate limiting backed by Redis or local sliding-window memory."""

from __future__ import annotations

import hashlib
import logging
import threading
import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

_MEM_LOCK = threading.Lock()
_MEM_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_REDIS_DOWN_UNTIL: float = 0.0
_REDIS_RETRY_COOLDOWN_SEC: float = 10.0


def reset_rate_limits() -> None:
    """Clear in-memory rate-limit buckets cleanly (intended for test isolation)."""
    global _REDIS_DOWN_UNTIL
    with _MEM_LOCK:
        _MEM_BUCKETS.clear()
        _REDIS_DOWN_UNTIL = 0.0


def _client_identifier(request: Request) -> str:
    settings: Settings | None = getattr(request.app.state, "settings", None)
    if settings and settings.trust_proxy_headers:
        forwarded = (request.headers.get("x-forwarded-for") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


_MAX_MEM_BUCKETS = 4096


def _consume_memory_bucket(bucket_key: str, *, limit: int, window_sec: int) -> tuple[bool, int]:
    now = time.monotonic()
    cutoff = now - window_sec
    with _MEM_LOCK:
        if bucket_key not in _MEM_BUCKETS and len(_MEM_BUCKETS) >= _MAX_MEM_BUCKETS:
            stale = [k for k, dq in _MEM_BUCKETS.items() if not dq or dq[-1] <= cutoff]
            for sk in stale:
                _MEM_BUCKETS.pop(sk, None)
            if len(_MEM_BUCKETS) >= _MAX_MEM_BUCKETS:
                _MEM_BUCKETS.pop(next(iter(_MEM_BUCKETS)), None)
        q = _MEM_BUCKETS[bucket_key]
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            retry_after = max(1, int(window_sec - (now - q[0])) + 1)
            return False, retry_after
        q.append(now)
        return True, 0


def _consume_redis_bucket(
    request: Request, bucket_key: str, *, limit: int, window_sec: int
) -> tuple[bool, int] | None:
    global _REDIS_DOWN_UNTIL
    settings: Settings | None = getattr(request.app.state, "settings", None)
    if settings and settings.standalone_mode:
        return None
    if time.monotonic() < _REDIS_DOWN_UNTIL:
        return None
    redis_client = getattr(request.app.state, "redis_client", None)
    if redis_client is None:
        return None
    raw_client = getattr(redis_client, "_client", None)
    if raw_client is None:
        return None
    try:
        key = f"leadx:rl:{bucket_key}"
        lua = (
            "local c = redis.call('INCR', KEYS[1]) "
            "if c == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end "
            "local t = redis.call('TTL', KEYS[1]) "
            "if t < 0 then redis.call('EXPIRE', KEYS[1], ARGV[1]) t = tonumber(ARGV[1]) end "
            "return {c, t}"
        )
        if hasattr(raw_client, "eval"):
            count, ttl = raw_client.eval(lua, 1, key, window_sec)
        else:
            pipe = raw_client.pipeline()
            pipe.incr(key)
            pipe.ttl(key)
            count, ttl = pipe.execute()
            if int(ttl) < 0:
                raw_client.expire(key, window_sec)
                ttl = window_sec
        _REDIS_DOWN_UNTIL = 0.0
        if int(count) > limit:
            return False, max(1, int(ttl))
        return True, 0
    except Exception as exc:
        _REDIS_DOWN_UNTIL = time.monotonic() + _REDIS_RETRY_COOLDOWN_SEC
        logger.debug("Redis rate-limit fallback to memory (%s).", type(exc).__name__)
        return None


def enforce_rate_limit(
    request: Request,
    *,
    scope: str,
    limit_per_minute: int,
    key_hint: str | None = None,
    ignore_client_ip: bool = False,
) -> None:
    """Enforce per-minute request quota cleanly, raising HTTP 429 when exceeded."""
    if limit_per_minute <= 0:
        return
    client_id = "global" if ignore_client_ip else _client_identifier(request)
    raw_key = f"{scope}:{client_id}:{key_hint or ''}"
    bucket_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:32]
    res = _consume_redis_bucket(request, bucket_key, limit=limit_per_minute, window_sec=60)
    if res is None:
        allowed, retry_after = _consume_memory_bucket(
            bucket_key, limit=limit_per_minute, window_sec=60
        )
    else:
        allowed, retry_after = res
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please wait before retrying.",
            headers={"Retry-After": str(retry_after)},
        )


def rate_limit_auth(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    enforce_rate_limit(
        request,
        scope="auth",
        limit_per_minute=settings.rate_limit_auth_per_minute,
    )


def rate_limit_discovery(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    enforce_rate_limit(
        request,
        scope="discovery",
        limit_per_minute=settings.rate_limit_discovery_per_minute,
    )


def rate_limit_expensive(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> None:
    enforce_rate_limit(
        request,
        scope="expensive",
        limit_per_minute=max(5, settings.rate_limit_discovery_per_minute // 2),
    )
