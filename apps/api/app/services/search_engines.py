"""Open multi-engine lookup (Bing + DuckDuckGo) for websites and public provider directories."""

from __future__ import annotations

import base64
import html as html_lib
import logging
import re
from dataclasses import asdict, dataclass, field
from urllib.parse import parse_qs, quote_plus, unquote, urlsplit

import httpx

from app.services import domain_matcher, local_cache, outbound_guard

logger = logging.getLogger(__name__)

_AGGREGATOR_HOSTS = {
    "yelp.com",
    "healthgrades.com",
    "doximity.com",
    "webmd.com",
    "vitals.com",
    "zocdoc.com",
    "npidb.org",
    "hipaaspace.com",
    "npiprofile.com",
    "nppes.cms.hhs.gov",
    "mapquest.com",
    "yellowpages.com",
    "whitepages.com",
    "bbb.org",
    "facebook.com",
    "linkedin.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "wikipedia.org",
    "sharecare.com",
    "castleconnolly.com",
    "usnews.com",
    "medicare.gov",
    "google.com",
    "bing.com",
    "duckduckgo.com",
    "microsoft.com",
    "gstatic.com",
    "googleapis.com",
    "googleusercontent.com",
    "cloudfront.net",
    "w3.org",
    "schema.org",
    "cloudflare.com",
}

_LINK_TAG_RE = re.compile(
    r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
    re.IGNORECASE | re.DOTALL,
)
_DDG_LINK_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)
_STOP_WORDS = {
    "clinic",
    "medical",
    "center",
    "care",
    "health",
    "healthcare",
    "associates",
    "group",
    "llc",
    "inc",
    "pc",
    "pllc",
    "dr",
    "md",
    "do",
    "dds",
    "practice",
}

_SEARCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}


@dataclass
class PublicProfileMatches:
    yelp_url: str | None = None
    doximity_url: str | None = None
    healthgrades_url: str | None = None
    linkedin_url: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None
    verified_sources: list[str] = field(default_factory=list)
    snippets_summary: str = ""
    activity_signals: list[str] = field(default_factory=list)


def _root_host(url: str) -> str:
    host = (urlsplit(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    return host


def _facility_core_tokens(facility_name: str) -> list[str]:
    return [
        t
        for t in re.findall(r"[a-z0-9]{3,}", (facility_name or "").lower())
        if t not in _STOP_WORDS
    ]


def _unwrap_search_href(raw_href: str) -> str:
    href = html_lib.unescape(raw_href).strip()
    if "duckduckgo.com" in href and "uddg=" in href:
        qs = parse_qs(urlsplit(href).query)
        if qs.get("uddg"):
            href = unquote(qs["uddg"][0])
    elif "bing.com/ck/a" in href:
        qs = parse_qs(urlsplit(href).query)
        u_param = (qs.get("u") or [""])[0]
        if u_param.startswith("a1") and len(u_param) > 4:
            b64 = u_param[2:]
            b64 += "=" * (-len(b64) % 4)
            try:
                decoded = base64.urlsafe_b64decode(b64.encode("ascii")).decode(
                    "utf-8", errors="ignore"
                )
                if decoded.startswith(("http://", "https://")):
                    href = decoded
            except Exception as exc:
                logger.debug("Bing redirect decode skipped (%s).", type(exc).__name__)
    elif href.startswith("//"):
        href = "https:" + href
    return href


def _is_relevant_first_party_url(candidate_url: str, facility_name: str) -> bool:
    parsed = urlsplit(candidate_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = _root_host(candidate_url)
    if not host or "." not in host:
        return False
    blocked, _ = domain_matcher.is_blocklisted_domain(host)
    if blocked:
        return False
    if any(host == agg or host.endswith(f".{agg}") for agg in _AGGREGATOR_HOSTS):
        return False

    name_tokens = domain_matcher.core_name_tokens(facility_name)
    if not name_tokens:
        return False
    compact_host = re.sub(r"[^a-z0-9]", "", host)
    exact_hits = [tok for tok in name_tokens[:4] if len(tok) >= 4 and tok in compact_host]
    return len(exact_hits) >= 2 or (
        len(exact_hits) == 1 and (len(name_tokens) == 1 or len(exact_hits[0]) >= 6)
    )


def extract_candidate_website_from_html(html: str, facility_name: str) -> str | None:
    """Extract highest-relevance first-party clinic URL from Bing or DuckDuckGo HTML."""
    candidates: list[str] = []
    for raw_href, _anchor in _LINK_TAG_RE.findall(html):
        href = _unwrap_search_href(raw_href)
        if not href.startswith(("http://", "https://")):
            continue
        if _is_relevant_first_party_url(href, facility_name):
            parsed = urlsplit(href)
            clean_root = f"https://{parsed.hostname}"
            if clean_root not in candidates:
                candidates.append(clean_root)
    return candidates[0] if candidates else None


def extract_directory_profiles_from_html(
    html: str, facility_name: str, *, engine_label: str = "Bing"
) -> PublicProfileMatches:
    """Extract real indexed Doximity, Yelp, Healthgrades & social URLs + snippet context."""
    matches = PublicProfileMatches()
    tokens = _facility_core_tokens(facility_name)
    snippet_bits: list[str] = []

    for raw_href, raw_anchor in _LINK_TAG_RE.findall(html):
        href = _unwrap_search_href(raw_href)
        if not href.startswith(("http://", "https://")):
            continue
        host = _root_host(href)
        anchor_text = re.sub(r"<[^>]+>", " ", html_lib.unescape(raw_anchor))
        anchor_text = re.sub(r"\s+", " ", anchor_text).strip()
        haystack = f"{href.lower()} {anchor_text.lower()}"

        # Require at least 1 core clinic name token when available so results match the entity
        if tokens and not any(tok in haystack for tok in tokens[:3]):
            continue

        clean_url = href.split("?")[0] if "yelp.com/biz/" in href else href

        if (host == "yelp.com" or host.endswith(".yelp.com")) and "/biz/" in href.lower():
            if not matches.yelp_url:
                matches.yelp_url = clean_url
                matches.verified_sources.append(f"{engine_label} -> Yelp")
                if anchor_text:
                    snippet_bits.append(f"Yelp: {anchor_text[:120]}")
        elif host == "doximity.com" or host.endswith(".doximity.com"):
            lower_href = href.lower()
            if not matches.doximity_url and ("/pub/" in lower_href or "/clinical" in lower_href):
                matches.doximity_url = clean_url
                matches.verified_sources.append(f"{engine_label} -> Doximity")
                if anchor_text:
                    snippet_bits.append(f"Doximity: {anchor_text[:120]}")
        elif host == "healthgrades.com" or host.endswith(".healthgrades.com"):
            if not matches.healthgrades_url and (
                "/physician/" in href.lower()
                or "/dentist/" in href.lower()
                or "/group-directory/" in href.lower()
            ):
                matches.healthgrades_url = clean_url
                matches.verified_sources.append(f"{engine_label} -> Healthgrades")
                if anchor_text:
                    snippet_bits.append(f"Healthgrades: {anchor_text[:120]}")
        elif host == "linkedin.com" or host.endswith(".linkedin.com"):
            if not matches.linkedin_url and (
                "/company/" in href.lower() or "/in/" in href.lower()
            ):
                matches.linkedin_url = clean_url
                matches.verified_sources.append(f"{engine_label} -> LinkedIn")
                if anchor_text:
                    snippet_bits.append(f"LinkedIn: {anchor_text[:120]}")
        elif host == "facebook.com" or host.endswith(".facebook.com"):
            if not matches.facebook_url and "/sharer" not in href.lower():
                matches.facebook_url = clean_url
                matches.verified_sources.append(f"{engine_label} -> Facebook")
                if anchor_text:
                    snippet_bits.append(f"Facebook: {anchor_text[:120]}")
        elif host == "instagram.com" or host.endswith(".instagram.com"):
            if not matches.instagram_url:
                matches.instagram_url = clean_url
                matches.verified_sources.append(f"{engine_label} -> Instagram")
                if anchor_text:
                    snippet_bits.append(f"Instagram: {anchor_text[:120]}")

    matches.verified_sources = list(dict.fromkeys(matches.verified_sources))
    matches.snippets_summary = "; ".join(snippet_bits[:3])

    activity: list[str] = []
    lower_snippets = " ".join(snippet_bits).lower()
    if any(
        k in lower_snippets
        for k in ("now hiring", "hiring biller", "hiring coder", "join our team")
    ):
        activity.append("Public hiring activity mentioned")
    if any(
        k in lower_snippets
        for k in ("now open", "grand opening", "new location", "new office")
    ):
        activity.append("New opening or location expansion snippet")
    if any(k in lower_snippets for k in ("welcomes dr", "joined the practice", "new physician")):
        activity.append("New physician onboarding announcement")
    matches.activity_signals = activity
    return matches


def _merge_profile_matches(
    a: PublicProfileMatches, b: PublicProfileMatches
) -> PublicProfileMatches:
    sources = list(dict.fromkeys([*a.verified_sources, *b.verified_sources]))
    summary = " | ".join(s for s in [a.snippets_summary, b.snippets_summary] if s)
    activity = list(dict.fromkeys([*a.activity_signals, *b.activity_signals]))
    return PublicProfileMatches(
        yelp_url=a.yelp_url or b.yelp_url,
        doximity_url=a.doximity_url or b.doximity_url,
        healthgrades_url=a.healthgrades_url or b.healthgrades_url,
        linkedin_url=a.linkedin_url or b.linkedin_url,
        facebook_url=a.facebook_url or b.facebook_url,
        instagram_url=a.instagram_url or b.instagram_url,
        verified_sources=sources,
        snippets_summary=summary[:400],
        activity_signals=activity,
    )


async def find_official_website(
    *,
    facility_name: str,
    city: str | None,
    state: str | None,
    country: str = "US",
    cache_db_path: str | None = None,
    timeout: float = 5.0,
) -> str | None:
    """Resolve an official clinic website domain via Bing + DuckDuckGo search."""
    clean_name = (facility_name or "").strip()
    if not clean_name:
        return None

    cache_key = f"sitefind:{country}:{state or ''}:{city or ''}:{clean_name.lower()}"
    if cache_db_path:
        cached = local_cache.get_cached_onsite(cache_db_path, cache_key)
        if cached and "website_url" in cached:
            return cached["website_url"]

    query_parts = [clean_name, city or "", state or "", "official site"]
    query = " ".join(p for p in query_parts if p).strip()
    ddg_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
    bing_url = f"https://www.bing.com/search?q={quote_plus(query)}"

    resolved: str | None = None
    any_http_ok = False
    try:
        eff_timeout = max(min(timeout, 8.0), 0.5)
        client_timeout = httpx.Timeout(eff_timeout, connect=min(eff_timeout, 4.0))
        async with httpx.AsyncClient(timeout=client_timeout, follow_redirects=True) as client:
            for search_url in (bing_url, ddg_url):
                try:
                    resp = await outbound_guard.guarded_async_request(
                        client,
                        "GET",
                        search_url,
                        headers=_SEARCH_HEADERS,
                        check_challenge_body=True,
                    )
                    if resp.status_code == 200:
                        any_http_ok = True
                        resolved = extract_candidate_website_from_html(resp.text, clean_name)
                        if resolved:
                            break
                except outbound_guard.CircuitOpenError:
                    continue
                except Exception as exc:
                    logger.debug(
                        "Search engine request failed (%s): %s",
                        urlsplit(search_url).hostname or "search",
                        type(exc).__name__,
                    )
                    continue
    except Exception as exc:
        logger.debug("Open web search skipped for %s: %s", clean_name, type(exc).__name__)

    if cache_db_path and (resolved or any_http_ok):
        local_cache.set_cached_onsite(
            cache_db_path, cache_key, {"website_url": resolved}, ttl_hours=168
        )
    return resolved


async def verify_public_profiles(
    *,
    facility_name: str,
    city: str | None,
    state: str | None,
    country: str = "US",
    cache_db_path: str | None = None,
    timeout: float = 5.0,
) -> PublicProfileMatches:
    """Check Bing & DuckDuckGo indexes for Doximity, Yelp, Healthgrades & social URLs."""
    clean_name = (facility_name or "").strip()
    if not clean_name:
        return PublicProfileMatches()

    cache_key = f"profiles:{country}:{state or ''}:{city or ''}:{clean_name.lower()}"
    if cache_db_path:
        cached = local_cache.get_cached_onsite(cache_db_path, cache_key)
        if cached:
            allowed = set(PublicProfileMatches.__dataclass_fields__)
            return PublicProfileMatches(**{k: v for k, v in cached.items() if k in allowed})

    dir_query = " ".join(
        p
        for p in [
            clean_name,
            city or "",
            state or "",
            "(yelp OR healthgrades OR doximity OR linkedin)",
        ]
        if p
    )
    bing_url = f"https://www.bing.com/search?q={quote_plus(dir_query)}"
    ddg_url = f"https://html.duckduckgo.com/html/?q={quote_plus(dir_query)}"

    combined = PublicProfileMatches()
    any_http_ok = False
    try:
        eff_timeout = max(min(timeout, 8.0), 0.5)
        client_timeout = httpx.Timeout(eff_timeout, connect=min(eff_timeout, 4.0))
        async with httpx.AsyncClient(timeout=client_timeout, follow_redirects=True) as client:
            for engine_label, search_url in (("Bing", bing_url), ("DuckDuckGo", ddg_url)):
                try:
                    resp = await outbound_guard.guarded_async_request(
                        client,
                        "GET",
                        search_url,
                        headers=_SEARCH_HEADERS,
                        check_challenge_body=True,
                    )
                    if resp.status_code == 200:
                        any_http_ok = True
                        found = extract_directory_profiles_from_html(
                            resp.text, clean_name, engine_label=engine_label
                        )
                        combined = _merge_profile_matches(combined, found)
                        if len(combined.verified_sources) >= 2:
                            break
                except outbound_guard.CircuitOpenError:
                    continue
                except Exception as exc:
                    logger.debug(
                        "Search engine request failed (%s): %s",
                        urlsplit(search_url).hostname or "search",
                        type(exc).__name__,
                    )
                    continue
    except Exception as exc:
        logger.debug(
            "Public profile verification skipped for %s: %s", clean_name, type(exc).__name__
        )

    if cache_db_path and (combined.verified_sources or any_http_ok):
        local_cache.set_cached_onsite(
            cache_db_path, cache_key, asdict(combined), ttl_hours=168
        )
    return combined
