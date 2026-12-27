"""Opt-in single-lead browser verification with SSRF checks, timeouts, and HTTP fallback."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import importlib
import json
import logging
import os
import re
import socket
import struct
import time
import weakref
from dataclasses import asdict
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import Settings
from app.services import local_cache, onsite_scraper, outbound_guard
from app.services.outbound import (
    OutboundPolicyError,
    is_safe_browser_request_url,
    validate_https_destination,
)

logger = logging.getLogger(__name__)

_BROWSER_SEMAPHORES: weakref.WeakKeyDictionary[
    asyncio.AbstractEventLoop, asyncio.Semaphore
] = weakref.WeakKeyDictionary()
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def _get_browser_semaphore() -> asyncio.Semaphore:
    """Return a loop-bound semaphore so multi-loop runners never fail on stale loop refs."""
    loop = asyncio.get_running_loop()
    sem = _BROWSER_SEMAPHORES.get(loop)
    if sem is None:
        sem = asyncio.Semaphore(1)
        _BROWSER_SEMAPHORES[loop] = sem
    return sem


def _extract_title(html: str) -> str | None:
    m = _TITLE_RE.search(html or "")
    if not m:
        return None
    clean = re.sub(r"\s+", " ", m.group(1)).strip()
    return clean[:140] if clean else None


_MAX_CDP_FRAME_BYTES = 10_000_000


def _resolve_cdp_target(ws_url: str) -> tuple[str, int, str, str]:
    """Resolve CDP endpoint hostname -> IP and safe Host header for Docker/remote Chromium."""
    raw = (ws_url or "").strip()
    if "://" not in raw:
        raw = f"http://{raw}"
    parsed = urlsplit(raw)
    is_tls = parsed.scheme in {"https", "wss"}
    orig_host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if is_tls else 9222)
    connect_host = orig_host
    if not is_tls and orig_host not in {"127.0.0.1", "localhost", "::1"}:
        try:
            infos = socket.getaddrinfo(orig_host, port, type=socket.SOCK_STREAM)
            if infos:
                connect_host = str(infos[0][4][0])
        except OSError:
            pass
    bracketed = f"[{connect_host}]" if ":" in connect_host else connect_host
    http_scheme = "https" if is_tls else "http"
    http_base = f"{http_scheme}://{bracketed}:{port}"
    host_header = f"{orig_host}:{port}" if is_tls else f"127.0.0.1:{port}"
    return connect_host, port, http_base, host_header


class _CdpWebSocket:
    """Minimal pure-Python async RFC 6455 WebSocket client for headless Chrome CDP."""

    def __init__(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._closed = False

    @classmethod
    async def connect(
        cls,
        host: str,
        port: int,
        path: str,
        host_header: str,
        timeout: float,
        *,
        use_tls: bool = False,
        server_hostname: str | None = None,
    ) -> _CdpWebSocket:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(
                host,
                port,
                ssl=use_tls or None,
                server_hostname=server_hostname if use_tls else None,
            ),
            timeout=timeout,
        )
        try:
            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET {path} HTTP/1.1\r\n"
                f"Host: {host_header}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            )
            writer.write(req.encode("ascii"))
            await asyncio.wait_for(writer.drain(), timeout=timeout)
            raw_hdr = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=timeout)
            status_line = raw_hdr.split(b"\r\n", 1)[0].decode("latin1", errors="ignore")
            if " 101 " not in status_line:
                raise RuntimeError(f"CDP WebSocket handshake rejected: {status_line[:80]}")
            # RFC 6455 Sec-WebSocket-Accept requires SHA-1 by specification.
            expected_accept = base64.b64encode(
                hashlib.sha1(  # noqa: S324
                    f"{ws_key}258EAFA5-E914-47DA-95CA-C5AB0DC85B11".encode("ascii")
                ).digest()
            ).decode("ascii")
            if expected_accept.encode("ascii") not in raw_hdr:
                raise RuntimeError("CDP WebSocket handshake invalid Sec-WebSocket-Accept header")
            return cls(reader, writer)
        except BaseException:
            writer.close()
            try:
                await asyncio.wait_for(writer.wait_closed(), timeout=1.0)
            except Exception:
                pass
            raise

    def _encode_frame(self, opcode: int, payload: bytes) -> bytes:
        header = bytearray([0x80 | (opcode & 0x0F)])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        mask = os.urandom(4)
        header.extend(mask)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        return bytes(header) + masked

    async def send_json(self, obj: dict[str, Any], *, timeout: float = 5.0) -> None:
        raw = json.dumps(obj).encode("utf-8")
        self._writer.write(self._encode_frame(0x1, raw))
        await asyncio.wait_for(self._writer.drain(), timeout=timeout)

    async def recv_json(self, timeout: float) -> dict[str, Any] | None:
        deadline = time.monotonic() + max(0.05, timeout)
        chunks: list[bytes] = []
        total_bytes = 0
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("CDP frame read deadline exceeded")
            hdr = await asyncio.wait_for(self._reader.readexactly(2), timeout=rem)
            fin = bool(hdr[0] & 0x80)
            opcode = hdr[0] & 0x0F
            masked = bool(hdr[1] & 0x80)
            length = hdr[1] & 0x7F
            if length == 126:
                rem = max(0.05, deadline - time.monotonic())
                length = struct.unpack(
                    "!H", await asyncio.wait_for(self._reader.readexactly(2), timeout=rem)
                )[0]
            elif length == 127:
                rem = max(0.05, deadline - time.monotonic())
                length = struct.unpack(
                    "!Q", await asyncio.wait_for(self._reader.readexactly(8), timeout=rem)
                )[0]
            if length > _MAX_CDP_FRAME_BYTES:
                raise RuntimeError("CDP WebSocket frame exceeds max allowed size")
            if opcode >= 0x8 and length > 125:
                raise RuntimeError("Invalid RFC 6455 control frame length")
            mask = (
                await asyncio.wait_for(
                    self._reader.readexactly(4), timeout=max(0.05, deadline - time.monotonic())
                )
                if masked
                else b""
            )
            payload = (
                await asyncio.wait_for(
                    self._reader.readexactly(length), timeout=max(0.05, deadline - time.monotonic())
                )
                if length
                else b""
            )
            if masked and mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))

            if opcode == 0x8:  # Close
                self._closed = True
                return None
            if opcode == 0x9:  # Ping -> Pong
                self._writer.write(self._encode_frame(0xA, payload))
                await asyncio.wait_for(
                    self._writer.drain(), timeout=max(0.05, deadline - time.monotonic())
                )
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode in {0x0, 0x1, 0x2}:
                total_bytes += len(payload)
                if total_bytes > _MAX_CDP_FRAME_BYTES:
                    raise RuntimeError("CDP WebSocket message exceeds max allowed size")
                chunks.append(payload)
                if fin:
                    text = b"".join(chunks).decode("utf-8", errors="replace")
                    return json.loads(text)

    async def close(self) -> None:
        if not self._closed:
            self._closed = True
            try:
                self._writer.write(self._encode_frame(0x8, b""))
                await asyncio.wait_for(self._writer.drain(), timeout=1.0)
            except Exception:
                pass
        self._writer.close()
        try:
            await asyncio.wait_for(self._writer.wait_closed(), timeout=1.0)
        except Exception:
            pass


async def _fetch_rendered_via_cdp(
    target_url: str,
    *,
    ws_url: str,
    timeout_sec: int,
) -> tuple[int | None, str | None, str]:
    """Open an isolated tab in remote Chromium CDP sidecar, enforce SSRF, and read HTML."""
    raw_parsed = urlsplit(ws_url if "://" in ws_url else f"http://{ws_url}")
    use_tls = raw_parsed.scheme in {"https", "wss"}
    connect_host, port, http_base, host_header = await asyncio.to_thread(
        _resolve_cdp_target, ws_url
    )
    cdp_headers = {"Host": host_header}
    target_id: str | None = None
    ws: _CdpWebSocket | None = None

    async with httpx.AsyncClient(
        timeout=min(float(timeout_sec), 6.0), trust_env=False
    ) as cdp_http:
        try:
            resp = await cdp_http.put(f"{http_base}/json/new?about:blank", headers=cdp_headers)
            if resp.status_code == 405:
                resp = await cdp_http.get(f"{http_base}/json/new?about:blank", headers=cdp_headers)
            resp.raise_for_status()
            target_info = resp.json()
            target_id = str(target_info.get("id") or "")
            raw_ws = str(target_info.get("webSocketDebuggerUrl") or "")
            if not raw_ws:
                raise RuntimeError("CDP sidecar returned no webSocketDebuggerUrl")
            ws_parts = urlsplit(raw_ws)
            ws_path = f"{ws_parts.path or '/'}" + (f"?{ws_parts.query}" if ws_parts.query else "")

            deadline = time.monotonic() + float(timeout_sec) + 2.0
            ws = await _CdpWebSocket.connect(
                connect_host,
                port,
                ws_path,
                host_header,
                timeout=min(5.0, float(timeout_sec)),
                use_tls=use_tls,
                server_hostname=raw_parsed.hostname if use_tls else None,
            )

            next_id = 0
            status_code: int | None = None
            page_loaded = False
            main_frame_id: str | None = None
            nav_started = False

            async def _handle_event(msg: dict[str, Any]) -> None:
                nonlocal next_id, status_code, page_loaded
                method = str(msg.get("method") or "")
                params = msg.get("params") or {}
                if method == "Fetch.requestPaused":
                    req_id = str(params.get("requestId") or "")
                    req_url = str((params.get("request") or {}).get("url") or "")
                    if req_id:
                        next_id += 1
                        evt_cmd_id = next_id
                        if not is_safe_browser_request_url(req_url):
                            await ws.send_json(  # type: ignore[union-attr]
                                {
                                    "id": evt_cmd_id,
                                    "method": "Fetch.failRequest",
                                    "params": {
                                        "requestId": req_id,
                                        "errorReason": "BlockedByClient",
                                    },
                                }
                            )
                        else:
                            await ws.send_json(  # type: ignore[union-attr]
                                {
                                    "id": evt_cmd_id,
                                    "method": "Fetch.continueRequest",
                                    "params": {"requestId": req_id},
                                }
                            )
                elif method == "Network.responseReceived":
                    evt_frame = str(params.get("frameId") or "")
                    is_main = not main_frame_id or not evt_frame or evt_frame == main_frame_id
                    if (
                        nav_started
                        and is_main
                        and str(params.get("type") or "") == "Document"
                        and status_code is None
                    ):
                        raw_status = (params.get("response") or {}).get("status")
                        if isinstance(raw_status, int):
                            status_code = raw_status
                elif method in {"Page.loadEventFired", "Page.frameStoppedLoading"}:
                    evt_frame = str(params.get("frameId") or "")
                    if nav_started and (
                        method == "Page.loadEventFired"
                        or (main_frame_id and evt_frame == main_frame_id)
                    ):
                        page_loaded = True

            async def _call(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
                nonlocal next_id
                next_id += 1
                cmd_id = next_id
                await ws.send_json(  # type: ignore[union-attr]
                    {"id": cmd_id, "method": method, "params": params or {}}
                )
                while True:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        raise TimeoutError(f"CDP command {method} exceeded deadline")
                    msg = await ws.recv_json(timeout=rem)  # type: ignore[union-attr]
                    if msg is None:
                        raise RuntimeError("CDP WebSocket closed unexpectedly")
                    if msg.get("id") == cmd_id:
                        if msg.get("error"):
                            raise RuntimeError(str(msg["error"]))
                        return dict(msg.get("result") or {})
                    if "method" in msg:
                        await _handle_event(msg)

            await _call("Page.enable")
            await _call("Network.enable")
            await _call(
                "Fetch.enable",
                {"patterns": [{"urlPattern": "*", "requestStage": "Request"}]},
            )
            nav_started = True
            nav_res = await _call("Page.navigate", {"url": target_url})
            if nav_res.get("errorText"):
                raise RuntimeError(f"Browser navigation failed: {nav_res['errorText']}")
            if nav_res.get("frameId"):
                main_frame_id = str(nav_res["frameId"])

            while not page_loaded and time.monotonic() < deadline:
                try:
                    rem = min(1.0, max(0.2, deadline - time.monotonic()))
                    msg = await ws.recv_json(timeout=rem)
                    if msg is None:
                        break
                    if "method" in msg:
                        await _handle_event(msg)
                except TimeoutError:
                    break

            html_res = await _call(
                "Runtime.evaluate",
                {
                    "expression": (
                        "JSON.stringify({html: (document.documentElement ? "
                        "document.documentElement.outerHTML : ''), "
                        "title: (document.title || ''), "
                        "url: window.location.href})"
                    ),
                    "returnByValue": True,
                },
            )
            raw_json = str(((html_res.get("result") or {}).get("value")) or "{}")
            dom_info = json.loads(raw_json)
            final_href = str(dom_info.get("url") or "")
            if final_href and not is_safe_browser_request_url(final_href):
                raise OutboundPolicyError("Browser redirected to blocked internal destination")
            html = str(dom_info.get("html") or "")[:1_000_000]
            title = str(dom_info.get("title") or "").strip()[:140] or _extract_title(html)
            return status_code, title, html
        finally:
            if ws is not None:
                await ws.close()
            if target_id:
                try:
                    await cdp_http.get(
                        f"{http_base}/json/close/{target_id}",
                        headers=cdp_headers,
                    )
                except Exception:
                    pass


async def inspect_site_with_browser(
    website_url: str,
    *,
    settings: Settings,
) -> dict[str, Any]:
    """Render one website via Playwright (local or remote CDP), falling back safely to HTTP."""
    normalized = onsite_scraper._normalize_https_url(website_url)
    if not normalized:
        return {
            "website_url": website_url,
            "mode": "invalid_url",
            "reachable": False,
            "site_status": "no_site",
            "note": "No valid public HTTPS website URL available to inspect.",
        }

    # Strict SSRF guard before opening any browser connection
    try:
        validate_https_destination(normalized)
    except OutboundPolicyError as exc:
        return {
            "website_url": normalized,
            "mode": "blocked_policy",
            "reachable": False,
            "site_status": "blocked",
            "note": str(exc),
        }

    host = urlsplit(normalized).hostname or normalized
    browser_enabled = bool(settings.enable_browser_enrichment or settings.browser_ws_endpoint)
    timeout_sec = max(3, min(int(settings.browser_inspect_timeout_sec), 20))

    if not browser_enabled:
        http_res = await onsite_scraper.scrape_onsite_website(
            normalized,
            timeout=5.0,
            cache_db_path=settings.discovery_cache_path,
            force_refresh=True,
            ttl_hours=settings.discovery_cache_ttl_hours,
        )
        return {
            "website_url": normalized,
            "mode": "http_fallback",
            "reachable": http_res.reachable,
            "site_status": http_res.site_status,
            "page_title": http_res.page_title,
            "booking_cta_found": http_res.booking_cta_found,
            "email": http_res.email,
            "emails": http_res.emails,
            "email_mx_valid": http_res.email_mx_valid,
            "linkedin_url": http_res.linkedin_url,
            "facebook_url": http_res.facebook_url,
            "instagram_url": http_res.instagram_url,
            "detected_ehr": http_res.detected_ehr,
            "detected_portal": http_res.detected_portal,
            "estimated_providers_onsite": http_res.estimated_providers_onsite,
            "note": (
                "Headless browser inspection is disabled (ENABLE_BROWSER_ENRICHMENT=false); "
                "completed lightweight HTTP pre-check and contact extraction instead."
            ),
        }

    async with _get_browser_semaphore():
        slot_acquired = False
        try:
            await outbound_guard.acquire_host_async(host)
            slot_acquired = True
        except outbound_guard.CircuitOpenError as exc:
            return {
                "website_url": normalized,
                "mode": "circuit_open",
                "reachable": False,
                "site_status": "blocked",
                "note": str(exc),
            }

        try:
            ws_url = (settings.browser_ws_endpoint or "").strip()
            try:
                pw_mod = importlib.import_module("playwright.async_api")
                async_playwright = pw_mod.async_playwright

                async with async_playwright() as p:
                    if ws_url:
                        _, _, resolved_http_base, cdp_host_hdr = _resolve_cdp_target(ws_url)
                        browser = await p.chromium.connect_over_cdp(
                            resolved_http_base,
                            headers={"Host": cdp_host_hdr},
                            timeout=timeout_sec * 1000,
                        )
                    else:
                        browser = await p.chromium.launch(headless=True)
                    created_context = False
                    context = None
                    page = None
                    try:
                        if ws_url and browser.contexts:
                            context = browser.contexts[0]
                        else:
                            context = await browser.new_context(
                                user_agent=onsite_scraper.USER_AGENT,
                                java_script_enabled=True,
                            )
                            created_context = True
                        page = await context.new_page()

                        async def _route_guard(route: Any) -> None:
                            req_url = str(getattr(route.request, "url", "") or "")
                            if not is_safe_browser_request_url(req_url):
                                await route.abort("blockedbyclient")
                                return
                            await route.continue_()

                        await page.route("**/*", _route_guard)
                        resp = await page.goto(
                            normalized,
                            wait_until="domcontentloaded",
                            timeout=timeout_sec * 1000,
                        )
                        status_code = resp.status if resp else None
                        html = (await page.content())[:1_000_000]
                        title = (await page.title()) or _extract_title(html)
                    finally:
                        if page is not None:
                            await page.close()
                        if created_context and context is not None:
                            await context.close()
                        await browser.close()
            except ModuleNotFoundError:
                if not ws_url:
                    raise
                status_code, title, html = await _fetch_rendered_via_cdp(
                    normalized, ws_url=ws_url, timeout_sec=timeout_sec
                )

            if slot_acquired:
                outbound_guard.release_host_slot(host)
                slot_acquired = False

            if (
                status_code in {403, 429}
                or outbound_guard.looks_like_bot_challenge(html)
            ):
                outbound_guard.record_host_failure(
                    host,
                    policy=outbound_guard.get_runtime_policy(),
                    status_code=status_code or 403,
                    reason="Bot challenge or block during browser check",
                    trip_immediately=True,
                )
                return {
                    "website_url": normalized,
                    "mode": "browser_blocked",
                    "reachable": False,
                    "site_status": "challenge",
                    "page_title": title,
                    "note": (
                        "Site presented an access block or anti-bot challenge; paused host cleanly."
                    ),
                }

            if status_code is not None and status_code >= 400:
                return {
                    "website_url": normalized,
                    "mode": "browser",
                    "reachable": False,
                    "site_status": "unreachable" if status_code == 404 else "blocked",
                    "page_title": title,
                    "note": f"Browser received HTTP {status_code}; skipped caching error page.",
                }

            parsed = onsite_scraper.parse_onsite_html(normalized, html)
            if title and not parsed.page_title:
                parsed.page_title = title[:140]
            if parsed.email and parsed.email_mx_valid is None:
                parsed.email_mx_valid = await onsite_scraper.check_email_mx_valid(
                    parsed.email, cache_db_path=settings.discovery_cache_path
                )
            outbound_guard.record_host_success(host, status_code=status_code or 200)
            local_cache.set_cached_onsite(
                settings.discovery_cache_path,
                host,
                asdict(parsed),
                ttl_hours=settings.discovery_cache_ttl_hours,
            )
            return {
                "website_url": normalized,
                "mode": "browser",
                "reachable": parsed.reachable,
                "site_status": parsed.site_status,
                "page_title": parsed.page_title,
                "booking_cta_found": parsed.booking_cta_found,
                "email": parsed.email,
                "emails": parsed.emails,
                "email_mx_valid": parsed.email_mx_valid,
                "linkedin_url": parsed.linkedin_url,
                "facebook_url": parsed.facebook_url,
                "instagram_url": parsed.instagram_url,
                "detected_ehr": parsed.detected_ehr,
                "detected_portal": parsed.detected_portal,
                "estimated_providers_onsite": parsed.estimated_providers_onsite,
                "note": "Rendered live DOM via headless browser check and updated cache.",
            }
        except OutboundPolicyError as exc:
            if slot_acquired:
                outbound_guard.release_host_slot(host)
                slot_acquired = False
            return {
                "website_url": normalized,
                "mode": "blocked_policy",
                "reachable": False,
                "site_status": "blocked",
                "note": str(exc),
            }
        except ModuleNotFoundError:
            if slot_acquired:
                outbound_guard.release_host_slot(host)
                slot_acquired = False
            http_res = await onsite_scraper.scrape_onsite_website(
                normalized,
                timeout=5.0,
                cache_db_path=settings.discovery_cache_path,
                force_refresh=True,
                ttl_hours=settings.discovery_cache_ttl_hours,
            )
            return {
                "website_url": normalized,
                "mode": "http_fallback",
                "reachable": http_res.reachable,
                "site_status": http_res.site_status,
                "page_title": http_res.page_title,
                "booking_cta_found": http_res.booking_cta_found,
                "email": http_res.email,
                "emails": http_res.emails,
                "email_mx_valid": http_res.email_mx_valid,
                "linkedin_url": http_res.linkedin_url,
                "facebook_url": http_res.facebook_url,
                "instagram_url": http_res.instagram_url,
                "detected_ehr": http_res.detected_ehr,
                "detected_portal": http_res.detected_portal,
                "estimated_providers_onsite": http_res.estimated_providers_onsite,
                "note": (
                    "Playwright is not installed in this slim container (set BROWSER_WS_ENDPOINT "
                    "to connect a browser sidecar); ran lightweight HTTP pre-check instead."
                ),
            }
        except Exception as exc:
            if slot_acquired:
                outbound_guard.release_host_slot(host)
                slot_acquired = False
            logger.debug("Browser inspection failed for %s: %s", normalized, type(exc).__name__)
            http_res = await onsite_scraper.scrape_onsite_website(
                normalized,
                timeout=4.0,
                cache_db_path=settings.discovery_cache_path,
                force_refresh=False,
                ttl_hours=settings.discovery_cache_ttl_hours,
            )
            return {
                "website_url": normalized,
                "mode": "http_fallback",
                "reachable": http_res.reachable,
                "site_status": http_res.site_status,
                "page_title": http_res.page_title,
                "booking_cta_found": http_res.booking_cta_found,
                "email": http_res.email,
                "emails": http_res.emails,
                "email_mx_valid": http_res.email_mx_valid,
                "linkedin_url": http_res.linkedin_url,
                "facebook_url": http_res.facebook_url,
                "instagram_url": http_res.instagram_url,
                "detected_ehr": http_res.detected_ehr,
                "detected_portal": http_res.detected_portal,
                "estimated_providers_onsite": http_res.estimated_providers_onsite,
                "note": (
                    f"Browser render failed ({type(exc).__name__}); returned cached/HTTP result."
                ),
            }
        finally:
            if slot_acquired:
                outbound_guard.release_host_slot(host)
