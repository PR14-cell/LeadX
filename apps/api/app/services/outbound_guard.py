"""Centralized per-host rate limiting, jittered pacing, Retry-After backoff, and circuit breaker."""

from __future__ import annotations

import asyncio
import contextvars
import email.utils
import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC
from typing import Any
from urllib.parse import urlsplit

import httpx

logger = logging.getLogger(__name__)

_API_HOSTS = {
    "places.googleapis.com",
    "npiregistry.cms.hhs.gov",
    "data.cms.gov",
    "api.cqc.org.uk",
    "generativelanguage.googleapis.com",
    "api.openai.com",
    "cloudflare-dns.com",
    "dns.google",
}

_TRANSIENT_RETRY_STATUSES = {429, 502, 503, 504}
_BREAKER_STATUSES = {403, 429, 502, 503, 504}
_CHALLENGE_MARKERS = (
    "cf-browser-verification",
    "attention required! | cloudflare",
    "checking your browser before accessing",
    "verify you are human",
    "unusual traffic from your computer",
    "please solve this captcha",
)


class CircuitOpenError(RuntimeError):
    """Raised when a target host circuit breaker is temporarily open."""

    def __init__(self, host: str, retry_after_sec: float, reason: str | None = None) -> None:
        self.host = host
        self.retry_after_sec = max(1.0, round(retry_after_sec, 1))
        self.reason = reason or "repeated rate-limits or blocks"
        super().__init__(
            f"Requests to {host} paused for {self.retry_after_sec:.0f}s ({self.reason})."
        )


@dataclass(frozen=True)
class HostGuardPolicy:
    api_max_concurrency: int = 2
    web_max_concurrency: int = 1
    min_delay_ms: int = 350
    jitter_ms: int = 250
    max_retries: int = 2
    circuit_failures: int = 3
    circuit_cooldown_sec: int = 120
    backoff_base_ms: int = 400
    max_retry_after_sec: float = 15.0


@dataclass
class _HostState:
    in_flight: int = 0
    next_allowed_at: float = 0.0
    consecutive_failures: int = 0
    circuit_open_until: float = 0.0
    last_reason: str | None = None
    last_status: int | None = None
    total_requests: int = 0
    total_retries: int = 0
    total_blocked: int = 0


_LOCK = threading.Lock()
_HOSTS: dict[str, _HostState] = {}
_MAX_TRACKED_HOSTS = 500
_POLICY_CTX: contextvars.ContextVar[HostGuardPolicy | None] = contextvars.ContextVar(
    "leadx_outbound_policy", default=None
)
_RUNTIME_POLICY_OVERRIDE: HostGuardPolicy | None = None


def set_runtime_policy(policy: HostGuardPolicy | None) -> None:
    """Apply runtime outbound guard policy overrides for current context and fallback."""
    global _RUNTIME_POLICY_OVERRIDE
    _POLICY_CTX.set(policy)
    with _LOCK:
        _RUNTIME_POLICY_OVERRIDE = policy


def get_runtime_policy(default_policy: HostGuardPolicy | None = None) -> HostGuardPolicy:
    ctx_pol = _POLICY_CTX.get()
    if ctx_pol is not None:
        return ctx_pol
    with _LOCK:
        if _RUNTIME_POLICY_OVERRIDE is not None:
            return _RUNTIME_POLICY_OVERRIDE
    return default_policy or HostGuardPolicy()


def reset_all_guards() -> None:
    """Clear all host rate-limit windows and circuit breakers cleanly."""
    with _LOCK:
        _HOSTS.clear()


def reset_host_circuit(host: str | None = None) -> None:
    """Reset one host circuit breaker or all hosts."""
    with _LOCK:
        if host is None:
            for st in _HOSTS.values():
                st.consecutive_failures = 0
                st.circuit_open_until = 0.0
                st.last_reason = None
        else:
            key = _normalize_host(host)
            st = _HOSTS.get(key)
            if st:
                st.consecutive_failures = 0
                st.circuit_open_until = 0.0
                st.last_reason = None


def _normalize_host(url_or_host: str) -> str:
    raw = (url_or_host or "").strip()
    if "://" in raw:
        parsed = urlsplit(raw)
        host = (parsed.hostname or "").lower()
    elif raw.startswith("[") and "]" in raw:
        host = raw[1 : raw.index("]")].lower()
    elif raw.count(":") > 1:
        # Bare IPv6 address literal
        host = raw.split("/")[0].lower()
    else:
        host = raw.split("/")[0].split(":")[0].lower()
    return host or "unknown"


def _concurrency_for_host(host: str, policy: HostGuardPolicy) -> int:
    if host in _API_HOSTS:
        return max(1, policy.api_max_concurrency)
    return max(1, policy.web_max_concurrency)


def _get_state(host: str) -> _HostState:
    st = _HOSTS.get(host)
    if st is None:
        if len(_HOSTS) >= _MAX_TRACKED_HOSTS:
            now = time.monotonic()
            idle = [
                k for k, v in _HOSTS.items() if v.in_flight == 0 and v.circuit_open_until <= now
            ]
            for old_key in idle[: max(1, len(_HOSTS) - _MAX_TRACKED_HOSTS + 1)]:
                _HOSTS.pop(old_key, None)
        st = _HostState()
        _HOSTS[host] = st
    return st


def _get_state_failures(host: str) -> int:
    with _LOCK:
        st = _HOSTS.get(_normalize_host(host))
        return st.consecutive_failures if st else 0


def parse_retry_after(header_value: str | None, *, cap_seconds: float = 15.0) -> float | None:
    """Parse HTTP Retry-After header (seconds or HTTP-date) safely capped."""
    if not header_value:
        return None
    raw = header_value.strip()
    if not raw:
        return None
    if raw.isdigit():
        return min(cap_seconds, max(0.5, float(int(raw))))
    try:
        target_dt = email.utils.parsedate_to_datetime(raw)
        if target_dt.tzinfo is None:
            target_dt = target_dt.replace(tzinfo=UTC)
        delta = target_dt.timestamp() - time.time()
        return min(cap_seconds, max(0.5, delta))
    except Exception:
        return None


def looks_like_bot_challenge(body_text: str | None) -> bool:
    """Detect Cloudflare / CAPTCHA / anti-bot interstitials without bypassing them."""
    if not body_text:
        return False
    sample = body_text[:16_000].lower()
    return any(marker in sample for marker in _CHALLENGE_MARKERS)


def _try_acquire_host_slot(host: str, policy: HostGuardPolicy) -> tuple[bool, float]:
    """Reserve a concurrency slot & paced window atomically. Raises CircuitOpenError if open."""
    now = time.monotonic()
    with _LOCK:
        st = _get_state(host)
        if st.circuit_open_until > now:
            raise CircuitOpenError(host, st.circuit_open_until - now, st.last_reason)

        max_conc = _concurrency_for_host(host, policy)
        if st.in_flight >= max_conc:
            return False, 0.05

        if st.next_allowed_at > now:
            return False, min(st.next_allowed_at - now, 0.25)

        st.in_flight += 1
        st.total_requests += 1
        delay_sec = max(0, policy.min_delay_ms) / 1000.0
        jitter_sec = (random.uniform(0, policy.jitter_ms) / 1000.0) if policy.jitter_ms > 0 else 0.0
        st.next_allowed_at = now + delay_sec + jitter_sec
        return True, 0.0


def _release_host_slot(host: str) -> None:
    with _LOCK:
        st = _HOSTS.get(host)
        if st and st.in_flight > 0:
            st.in_flight -= 1


def record_host_success(host: str, *, status_code: int = 200) -> None:
    norm = _normalize_host(host)
    now = time.monotonic()
    with _LOCK:
        st = _get_state(norm)
        # Never let a stale concurrent 200 close an active circuit opened by another request
        if st.circuit_open_until > now:
            return
        st.consecutive_failures = 0
        st.circuit_open_until = 0.0
        st.last_reason = None
        st.last_status = status_code


def record_host_failure(
    host: str,
    *,
    policy: HostGuardPolicy,
    status_code: int | None = None,
    reason: str = "request failed",
    retry_after_sec: float | None = None,
    trip_immediately: bool = False,
) -> None:
    norm = _normalize_host(host)
    now = time.monotonic()
    with _LOCK:
        st = _get_state(norm)
        st.last_status = status_code
        st.last_reason = reason
        if status_code in {403, 429} or "challenge" in reason.lower():
            st.total_blocked += 1
        st.consecutive_failures += 1
        if retry_after_sec and retry_after_sec > 0:
            st.next_allowed_at = max(st.next_allowed_at, now + retry_after_sec)
        if trip_immediately or st.consecutive_failures >= max(1, policy.circuit_failures):
            cooldown = max(float(policy.circuit_cooldown_sec), retry_after_sec or 0.0)
            st.circuit_open_until = now + cooldown
            logger.warning(
                "Circuit breaker opened for host=%s failures=%s cooldown=%.0fs reason=%s",
                norm,
                st.consecutive_failures,
                cooldown,
                reason,
            )


def note_host_retry(host: str) -> None:
    norm = _normalize_host(host)
    with _LOCK:
        _get_state(norm).total_retries += 1


def get_host_health_report() -> list[dict[str, Any]]:
    """Return non-sensitive rate-limit & circuit breaker telemetry per accessed host."""
    now = time.monotonic()
    with _LOCK:
        rows: list[dict[str, Any]] = []
        for host, st in sorted(_HOSTS.items()):
            remaining = max(0.0, st.circuit_open_until - now)
            row_state = (
                "open"
                if remaining > 0
                else ("degraded" if st.consecutive_failures > 0 else "healthy")
            )
            rows.append(
                {
                    "host": host,
                    "state": row_state,
                    "cooldown_remaining_sec": round(remaining, 1),
                    "consecutive_failures": st.consecutive_failures,
                    "total_requests": st.total_requests,
                    "total_retries": st.total_retries,
                    "total_blocked": st.total_blocked,
                    "last_status": st.last_status,
                    "last_reason": st.last_reason,
                }
            )
        return rows


def collect_open_circuit_warnings() -> list[str]:
    """Summarize currently paused hosts for API responses and streaming notifications."""
    warnings: list[str] = []
    for row in get_host_health_report():
        if row["state"] == "open":
            raw_reason = row["last_reason"] or "rate limit"
            if raw_reason in {"ConnectTimeout", "ConnectError"}:
                friendly = "outbound connection timed out (server network/DNS blocked or slow)"
            elif raw_reason == "ReadTimeout":
                friendly = "slow response timed out"
            else:
                friendly = raw_reason
            warnings.append(
                f"{row['host']} temporarily paused ({row['cooldown_remaining_sec']:.0f}s cooldown: "
                f"{friendly})."
            )
    return warnings


def _compute_backoff_delay(
    attempt: int, policy: HostGuardPolicy, retry_after_sec: float | None = None
) -> float:
    if retry_after_sec is not None:
        return min(policy.max_retry_after_sec, retry_after_sec)
    base = max(0.05, policy.backoff_base_ms / 1000.0)
    exp = base * (2**attempt)
    jitter = random.uniform(0.0, base)
    return min(policy.max_retry_after_sec, exp + jitter)


async def acquire_host_async(url_or_host: str, policy: HostGuardPolicy | None = None) -> str:
    host = _normalize_host(url_or_host)
    eff = get_runtime_policy(policy)
    while True:
        acquired, wait_sec = _try_acquire_host_slot(host, eff)
        if acquired:
            return host
        await asyncio.sleep(wait_sec)


def acquire_host_sync(url_or_host: str, policy: HostGuardPolicy | None = None) -> str:
    host = _normalize_host(url_or_host)
    eff = get_runtime_policy(policy)
    while True:
        acquired, wait_sec = _try_acquire_host_slot(host, eff)
        if acquired:
            return host
        time.sleep(wait_sec)


def release_host_slot(host: str) -> None:
    _release_host_slot(_normalize_host(host))


async def guarded_async_request(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    policy: HostGuardPolicy | None = None,
    check_challenge_body: bool = False,
    **kwargs: Any,
) -> httpx.Response:
    """Execute async httpx call with per-host pacing, Retry-After backoff, and circuit breaker."""
    eff = get_runtime_policy(policy)
    host = _normalize_host(url)
    max_attempts = max(1, eff.max_retries + 1)

    for attempt in range(max_attempts):
        await acquire_host_async(host, eff)
        try:
            if hasattr(client, "request"):
                resp = await client.request(method, url, **kwargs)
            else:
                caller = getattr(client, method.lower())
                resp = await caller(url, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            _release_host_slot(host)
            reason = type(exc).__name__
            is_connect_fail = isinstance(exc, httpx.ConnectTimeout | httpx.ConnectError)
            # Trip unreachable TCP hosts cleanly after 2 timeouts without retry storms
            trip_now = is_connect_fail and _get_state_failures(host) >= 1
            record_host_failure(
                host,
                policy=eff,
                status_code=None,
                reason=reason,
                trip_immediately=trip_now,
            )
            if not is_connect_fail and attempt + 1 < max_attempts:
                note_host_retry(host)
                await asyncio.sleep(_compute_backoff_delay(attempt, eff))
                continue
            raise
        except BaseException:
            _release_host_slot(host)
            raise
        _release_host_slot(host)

        if (
            check_challenge_body
            and resp.status_code in {200, 403}
            and looks_like_bot_challenge(getattr(resp, "text", None))
        ):
            record_host_failure(
                host,
                policy=eff,
                status_code=403,
                reason="Anti-bot challenge detected",
                trip_immediately=True,
            )
            raise CircuitOpenError(host, eff.circuit_cooldown_sec, "Anti-bot challenge detected")

        resp_headers = getattr(resp, "headers", None) or {}
        if resp.status_code in _TRANSIENT_RETRY_STATUSES:
            ra = parse_retry_after(
                resp_headers.get("Retry-After"), cap_seconds=eff.max_retry_after_sec
            )
            record_host_failure(
                host,
                policy=eff,
                status_code=resp.status_code,
                reason=f"HTTP {resp.status_code}",
                retry_after_sec=ra,
            )
            if attempt + 1 < max_attempts:
                note_host_retry(host)
                await asyncio.sleep(_compute_backoff_delay(attempt, eff, retry_after_sec=ra))
                continue
            return resp

        if resp.status_code in _BREAKER_STATUSES:
            record_host_failure(
                host,
                policy=eff,
                status_code=resp.status_code,
                reason=f"HTTP {resp.status_code}",
            )
            return resp

        if resp.status_code < 400:
            record_host_success(host, status_code=resp.status_code)
        return resp

    raise CircuitOpenError(host, eff.circuit_cooldown_sec, "Max retries reached")


def guarded_sync_request(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    policy: HostGuardPolicy | None = None,
    **kwargs: Any,
) -> httpx.Response:
    """Execute a sync httpx call with per-host pacing, Retry-After backoff, and circuit breaker."""
    eff = get_runtime_policy(policy)
    host = _normalize_host(url)
    max_attempts = max(1, eff.max_retries + 1)

    for attempt in range(max_attempts):
        acquire_host_sync(host, eff)
        try:
            if hasattr(client, "request"):
                resp = client.request(method, url, **kwargs)
            else:
                caller = getattr(client, method.lower())
                resp = caller(url, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            _release_host_slot(host)
            is_connect_fail = isinstance(exc, httpx.ConnectTimeout | httpx.ConnectError)
            trip_now = is_connect_fail and _get_state_failures(host) >= 1
            record_host_failure(
                host,
                policy=eff,
                status_code=None,
                reason=type(exc).__name__,
                trip_immediately=trip_now,
            )
            if not is_connect_fail and attempt + 1 < max_attempts:
                note_host_retry(host)
                time.sleep(_compute_backoff_delay(attempt, eff))
                continue
            raise
        except BaseException:
            _release_host_slot(host)
            raise
        _release_host_slot(host)

        resp_headers = getattr(resp, "headers", None) or {}
        if resp.status_code in _TRANSIENT_RETRY_STATUSES:
            ra = parse_retry_after(
                resp_headers.get("Retry-After"), cap_seconds=eff.max_retry_after_sec
            )
            record_host_failure(
                host,
                policy=eff,
                status_code=resp.status_code,
                reason=f"HTTP {resp.status_code}",
                retry_after_sec=ra,
            )
            if attempt + 1 < max_attempts:
                note_host_retry(host)
                time.sleep(_compute_backoff_delay(attempt, eff, retry_after_sec=ra))
                continue
            return resp

        if resp.status_code in _BREAKER_STATUSES:
            record_host_failure(
                host,
                policy=eff,
                status_code=resp.status_code,
                reason=f"HTTP {resp.status_code}",
            )
            return resp

        if resp.status_code < 400:
            record_host_success(host, status_code=resp.status_code)
        return resp

    raise CircuitOpenError(host, eff.circuit_cooldown_sec, "Max retries reached")


def run_sync_with_host_guard(
    url: str,
    fn: Callable[[], Any],
    *,
    policy: HostGuardPolicy | None = None,
    is_transient_exc: Callable[[BaseException], tuple[bool, int | None, str]] | None = None,
) -> Any:
    """Run any blocking network operation (e.g., SafeOutboundClient socket call) under guard."""
    eff = get_runtime_policy(policy)
    host = _normalize_host(url)
    max_attempts = max(1, eff.max_retries + 1)

    for attempt in range(max_attempts):
        acquire_host_sync(host, eff)
        try:
            result = fn()
        except BaseException as exc:
            _release_host_slot(host)
            if is_transient_exc:
                should_retry, status_code, reason = is_transient_exc(exc)
            else:
                should_retry, status_code, reason = (False, None, type(exc).__name__)
            ra = getattr(exc, "retry_after_sec", None)
            if (status_code in _BREAKER_STATUSES) or should_retry:
                record_host_failure(
                    host,
                    policy=eff,
                    status_code=status_code,
                    reason=reason,
                    retry_after_sec=ra,
                )
            if should_retry and attempt + 1 < max_attempts:
                note_host_retry(host)
                time.sleep(_compute_backoff_delay(attempt, eff, retry_after_sec=ra))
                continue
            raise
        _release_host_slot(host)
        record_host_success(host, status_code=200)
        return result

    raise CircuitOpenError(host, eff.circuit_cooldown_sec, "Max retries reached")
