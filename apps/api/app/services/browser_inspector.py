"""Opt-in single-lead browser verification with SSRF checks, timeouts, and HTTP fallback."""

from __future__ import annotations

import asyncio
import importlib
import logging
import re
import weakref
from dataclasses import asdict
from typing import Any
from urllib.parse import urlsplit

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
            pw_mod = importlib.import_module("playwright.async_api")
            async_playwright = pw_mod.async_playwright

            async with async_playwright() as p:
                ws_url = (settings.browser_ws_endpoint or "").strip()
                browser = (
                    await p.chromium.connect_over_cdp(ws_url, timeout=timeout_sec * 1000)
                    if ws_url
                    else await p.chromium.launch(headless=True)
                )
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
