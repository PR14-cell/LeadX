import asyncio
import html as html_lib
import json
import logging
import re
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.services import domain_matcher, local_cache, outbound_guard
from app.services.outbound import OutboundFetchError, SafeOutboundClient
from app.services.web_research import USER_AGENT, detect_technology_signals

logger = logging.getLogger(__name__)

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_OBFUSCATED_EMAIL_RE = re.compile(
    r"([A-Za-z0-9._%+-]+)\s*(?:\[\s*at\s*\]|\(\s*at\s*\))\s*([A-Za-z0-9.-]+\.[A-Za-z]{2,})",
    re.IGNORECASE,
)
_CFEMAIL_RE = re.compile(r'data-cfemail=["\']([0-9a-fA-F]{4,})["\']', re.IGNORECASE)
_CF_HREF_RE = re.compile(r"/cdn-cgi/l/email-protection#([0-9a-fA-F]{4,})", re.IGNORECASE)
_JSONLD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.IGNORECASE | re.DOTALL,
)
_HREF_RE = re.compile(r'href=["\']([^"\']+)["\']', re.IGNORECASE)
_PROVIDER_MENTION_RE = re.compile(
    r"\b(?:Dr\.\s+[A-Z][a-z]{2,}(?:\s+[A-Z][a-z]{2,})?|"
    r"[A-Z][a-z]{2,}\s+[A-Z][a-z]{2,},\s*(?:MD|DO|NP|PA-C|DDS|DMD|PharmD))\b"
)
_BLOCKED_EMAIL_DOMAINS = {
    "example.com",
    "example.org",
    "sentry.io",
    "wixpress.com",
    "wix.com",
    "squarespace.com",
    "godaddy.com",
    "wordpress.com",
    "shopify.com",
    "webflow.com",
    "weebly.com",
    "mysite.com",
    "domain.com",
    "email.com",
}
_BLOCKED_EMAIL_PREFIXES = (
    "noreply@",
    "no-reply@",
    "donotreply@",
    "webmaster@",
    "developer@",
    "wordpress@",
    "wix@",
    "squarespace@",
    "abuse@",
    "privacy@",
    "postmaster@",
)
_AGENCY_DOMAIN_HINTS = (
    "webdesign",
    "webdev",
    "marketing",
    "digitalagency",
    "creativestudio",
    "mediaagency",
    "seoagency",
)
_PRIORITY_PREFIXES = (
    "appointments@",
    "info@",
    "contact@",
    "office@",
    "frontdesk@",
    "admin@",
    "hello@",
    "care@",
    "clinic@",
    "support@",
)
_CONTACT_PATH_HINTS = ("/contact", "/contact-us", "/appointments", "/appointment", "/location")
_TEAM_PATH_HINTS = ("/providers", "/our-doctors", "/doctors", "/team", "/staff", "/about")
_RCM_SUBPAGE_HINTS = ("/careers", "/jobs", "/insurance", "/billing", "/patients")


_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_BOOKING_CTA_HINTS = (
    "book online",
    "book appointment",
    "book now",
    "schedule appointment",
    "request an appointment",
    "request appointment",
    "online scheduling",
    "zocdoc.com",
    "calendly.com",
    "acuityscheduling.com",
    "patient portal",
    "contact us",
)


@dataclass
class OnsiteIntelligence:
    website_url: str
    reachable: bool = False
    site_status: str = "no_site"
    page_title: str | None = None
    booking_cta_found: bool = False
    email: str | None = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    fax_numbers: list[str] = field(default_factory=list)
    email_mx_valid: bool | None = None
    linkedin_url: str | None = None
    facebook_url: str | None = None
    instagram_url: str | None = None
    twitter_url: str | None = None
    detected_ehr: list[str] = field(default_factory=list)
    detected_portal: str | None = None
    detected_scheduling: str | None = None
    estimated_providers_onsite: int = 0
    accepting_new_patients: bool | None = None
    telehealth_available: bool = False
    billing_coding_hiring: bool = False
    front_desk_hiring: bool = False
    prior_auth_mentions: bool = False
    accepted_insurances: list[str] = field(default_factory=list)
    hiring_evidence: list[str] = field(default_factory=list)
    new_provider_announcements: list[str] = field(default_factory=list)
    expansion_signals: list[str] = field(default_factory=list)
    domain_registered_date: str | None = None
    domain_age_days: int | None = None
    text_sample: str = ""
    from_cache: bool = False


_MULTIPART_PUBLIC_SUFFIXES = {
    "co.uk", "org.uk", "gov.uk", "ac.uk", "nhs.uk", "me.uk",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.in", "org.in", "net.in", "gov.in", "ac.in", "edu.in",
    "co.nz", "org.nz", "com.br", "co.jp", "co.za", "com.mx",
}


def _root_domain(host: str | None) -> str:
    clean = (host or "").lower().strip().rstrip(".")
    if clean.startswith("www."):
        clean = clean[4:]
    parts = clean.split(".")
    if len(parts) >= 3 and ".".join(parts[-2:]) in _MULTIPART_PUBLIC_SUFFIXES:
        return ".".join(parts[-3:])
    if len(parts) >= 2:
        return ".".join(parts[-2:])
    return clean


def _decode_cfemail(hex_str: str) -> str | None:
    """Decode Cloudflare email protection XOR hex string."""
    try:
        raw = bytes.fromhex(hex_str.strip())
        if len(raw) < 4:
            return None
        key = raw[0]
        decoded = bytes(b ^ key for b in raw[1:]).decode("utf-8", errors="ignore")
        return decoded if "@" in decoded else None
    except Exception:
        return None


def _extract_jsonld_blocks(raw_html: str) -> tuple[list[str], int]:
    """Extract emails and staff/provider counts from Schema.org JSON-LD blocks."""
    emails: list[str] = []
    provider_count = 0

    def _walk(node: Any) -> None:
        nonlocal provider_count
        if isinstance(node, list):
            for entry in node:
                _walk(entry)
            return
        if not isinstance(node, dict):
            return

        node_type = str(node.get("@type") or "").lower()
        email_val = node.get("email")
        if isinstance(email_val, str) and "@" in email_val:
            emails.append(email_val.replace("mailto:", "").strip())

        for list_key in ("employee", "employees", "member", "members", "physician", "staff"):
            members = node.get(list_key)
            if isinstance(members, list):
                provider_count = max(provider_count, len(members))

        if node_type == "physician":
            provider_count = max(provider_count, 1)

        for value in node.values():
            if isinstance(value, dict | list):
                _walk(value)

    for block in _JSONLD_RE.findall(raw_html):
        try:
            parsed = json.loads(block.strip())
            _walk(parsed)
        except Exception:
            continue

    return emails, provider_count


def _extract_emails_from_html(html: str, *, site_url: str | None = None) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    site_root = _root_domain(urlsplit(site_url or "").hostname)

    # Unescape HTML entities like &#64; or &commat; before scanning
    decoded_html = html_lib.unescape(html)

    def _add(raw_email: str) -> None:
        clean = raw_email.strip().lower().rstrip(".,;:")
        if "@" not in clean:
            return
        domain_part = clean.split("@")[-1]
        if any(
            clean.endswith(ext)
            for ext in (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".css", ".js", ".pdf")
        ):
            return
        if domain_part in _BLOCKED_EMAIL_DOMAINS or domain_matcher.is_blocklisted_email(clean):
            return
        if any(hint in domain_part for hint in _AGENCY_DOMAIN_HINTS):
            return
        if clean.startswith(_BLOCKED_EMAIL_PREFIXES):
            return
        if clean not in seen:
            seen.add(clean)
            found.append(clean)

    # 1. Explicit mailto links
    for href in _HREF_RE.findall(decoded_html):
        if href.lower().startswith("mailto:"):
            addr = href[7:].split("?")[0]
            _add(addr)

    # 2. Cloudflare obfuscated emails
    for hex_token in _CFEMAIL_RE.findall(html) + _CF_HREF_RE.findall(html):
        cf_decoded = _decode_cfemail(hex_token)
        if cf_decoded:
            _add(cf_decoded)

    # 3. JSON-LD emails
    jsonld_emails, _ = _extract_jsonld_blocks(html)
    for je in jsonld_emails:
        _add(je)

    # 4. Plain text emails
    for match in _EMAIL_RE.findall(decoded_html):
        _add(match)

    # 5. [at] / (at) obfuscation
    for user_part, host_part in _OBFUSCATED_EMAIL_RE.findall(decoded_html):
        _add(f"{user_part}@{host_part}")

    # Rank same-domain clinical emails above off-domain or generic vendor emails
    def _sort_key(email: str) -> tuple[int, int, int]:
        email_root = _root_domain(email.split("@")[-1])
        same_domain = 0 if (site_root and email_root == site_root) else 1
        priority_prefix = 0 if email.startswith(_PRIORITY_PREFIXES) else 1
        return (same_domain, priority_prefix, len(email))

    found.sort(key=_sort_key)
    return found


def find_subpage_urls(base_url: str, html: str, *, limit: int = 3) -> list[str]:
    """Find same-domain contact and provider-team subpages to crawl."""
    base_host = urlsplit(base_url).hostname
    if not base_host:
        return []

    contact_urls: list[str] = []
    team_urls: list[str] = []
    seen: set[str] = {base_url.rstrip("/")}

    for href in _HREF_RE.findall(html):
        lower = href.strip().lower()
        if not lower or lower.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        is_contact = any(hint in lower for hint in _CONTACT_PATH_HINTS)
        is_team = any(hint in lower for hint in _TEAM_PATH_HINTS)
        is_rcm = any(hint in lower for hint in _RCM_SUBPAGE_HINTS)
        if not (is_contact or is_team or is_rcm):
            continue

        resolved = urljoin(base_url, href.strip())
        parsed = urlsplit(resolved)
        if _root_domain(parsed.hostname) != _root_domain(base_host):
            continue
        if resolved.startswith("http://"):
            resolved = "https://" + resolved[7:]
        norm = resolved.split("#")[0].rstrip("/")
        if norm in seen:
            continue
        seen.add(norm)
        if is_contact:
            contact_urls.append(norm)
        else:
            team_urls.append(norm)

    return (contact_urls[:2] + team_urls[:2])[:limit]


def find_contact_subpage_url(base_url: str, html: str) -> str | None:
    """Find the best same-domain contact or appointments page URL if present in HTML."""
    candidates = find_subpage_urls(base_url, html, limit=1)
    return candidates[0] if candidates else None


def parse_onsite_html(website_url: str, html: str) -> OnsiteIntelligence:
    """Extract title, CTAs, emails, JSON-LD, social profiles, EHR signals, and clinician count."""
    if not html:
        return OnsiteIntelligence(
            website_url=website_url, reachable=False, site_status="unreachable"
        )

    if outbound_guard.looks_like_bot_challenge(html):
        title_m = _TITLE_RE.search(html)
        raw_t = (
            re.sub(r"\s+", " ", html_lib.unescape(title_m.group(1))).strip()[:120]
            if title_m
            else None
        )
        return OnsiteIntelligence(
            website_url=website_url,
            reachable=False,
            site_status="challenge",
            page_title=raw_t,
        )

    result = OnsiteIntelligence(website_url=website_url, reachable=True, site_status="ok")
    title_match = _TITLE_RE.search(html)
    if title_match:
        cleaned_title = re.sub(r"\s+", " ", html_lib.unescape(title_match.group(1))).strip()
        result.page_title = cleaned_title[:140] if cleaned_title else None

    # 1. Emails & JSON-LD structured provider counts
    emails = _extract_emails_from_html(html, site_url=website_url)
    _, jsonld_providers = _extract_jsonld_blocks(html)
    result.emails = emails[:5]
    result.email = emails[0] if emails else None

    # 1b. Detect fax numbers before scanning generic phone regexes so fax digits don't win phone[0]
    fax_found: list[str] = []
    seen_fax: set[str] = set()
    for m in re.findall(
        r"(?:fax|facsimile)\s*[:#\-]?\s*((?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4})",
        html,
        flags=re.IGNORECASE,
    ):
        d = re.sub(r"\D", "", m)[-10:]
        if len(d) == 10 and d not in seen_fax:
            seen_fax.add(d)
            fax_found.append(m.strip())
    result.fax_numbers = fax_found[:3]

    # 1c. Phones from tel: links & visible clinic contact text (excluding explicit fax lines)
    phones_found: list[str] = []
    seen_phone_digits: set[str] = set()
    for href in _HREF_RE.findall(html):
        if href.lower().startswith("tel:"):
            raw_p = href[4:].split("?")[0].strip()
            d = re.sub(r"\D", "", raw_p)
            if len(d) >= 7 and d[-10:] not in seen_phone_digits and d[-10:] not in seen_fax:
                seen_phone_digits.add(d[-10:])
                phones_found.append(raw_p)
    for m in re.findall(r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}", html):
        d = re.sub(r"\D", "", m)
        if len(d) >= 10 and d[-10:] not in seen_phone_digits and d[-10:] not in seen_fax:
            seen_phone_digits.add(d[-10:])
            phones_found.append(m.strip())
    result.phones = phones_found[:5]

    # 2. Social media links (match hostname cleanly to ignore tracking pixels/share params)
    for href in _HREF_RE.findall(html):
        lower_href = href.lower()
        if not lower_href.startswith("http"):
            continue
        parsed_social = urlsplit(lower_href)
        social_host = (parsed_social.hostname or "").removeprefix("www.")
        social_path = parsed_social.path or ""
        if (
            social_host in {"linkedin.com", "lnkd.in"} or social_host.endswith(".linkedin.com")
        ) and not result.linkedin_url:
            result.linkedin_url = href
        elif (
            (social_host == "facebook.com" or social_host.endswith(".facebook.com"))
            and "/sharer" not in social_path
            and not social_path.startswith("/tr")
            and not result.facebook_url
        ):
            result.facebook_url = href
        elif (
            (social_host == "instagram.com" or social_host.endswith(".instagram.com"))
            and not result.instagram_url
        ):
            result.instagram_url = href
        elif (
            social_host in {"twitter.com", "x.com"}
            or social_host.endswith((".twitter.com", ".x.com"))
        ) and not result.twitter_url:
            result.twitter_url = href

    # 3. Tech stack
    signals = detect_technology_signals(html)
    result.detected_ehr = [s.name for s in signals if s.category == "ehr"]
    result.detected_portal = next((s.name for s in signals if s.category == "patient_portal"), None)
    result.detected_scheduling = next((s.name for s in signals if s.category == "scheduling"), None)

    # 4. Text sample & clinician count
    text_only = re.sub(r"<script[^>]*>.*?</script>", " ", html, flags=re.IGNORECASE | re.DOTALL)
    text_only = re.sub(r"<style[^>]*>.*?</style>", " ", text_only, flags=re.IGNORECASE | re.DOTALL)
    text_only = re.sub(r"<[^>]+>", " ", text_only)
    text_only = re.sub(r"\s+", " ", html_lib.unescape(text_only)).strip()

    mentions = set(_PROVIDER_MENTION_RE.findall(text_only))
    result.estimated_providers_onsite = max(len(mentions), jsonld_providers)

    lower_text = text_only.lower()
    if "accepting new patients" in lower_text or "new patients welcome" in lower_text:
        result.accepting_new_patients = True
    if "telehealth" in lower_text or "virtual visit" in lower_text or "video visit" in lower_text:
        result.telehealth_available = True
    raw_lower = html.lower()
    if any(hint in lower_text or hint in raw_lower for hint in _BOOKING_CTA_HINTS):
        result.booking_cta_found = True

    # 5. Operational & RCM buying signals strictly from observed website content
    if any(k in lower_text for k in ("now hiring", "join our team", "careers", "open positions")):
        if any(
            k in lower_text
            for k in (
                "billing",
                "medical coder",
                "coding specialist",
                "revenue cycle",
                "rcm",
                "credentialing",
            )
        ):
            result.billing_coding_hiring = True
            result.hiring_evidence.append("Billing/coding/RCM role listed on practice site")
        if any(
            k in lower_text
            for k in (
                "front desk",
                "receptionist",
                "patient coordinator",
                "medical scheduler",
                "office manager",
            )
        ):
            result.front_desk_hiring = True
            result.hiring_evidence.append("Front-desk/scheduling hiring mentioned onsite")

    insurer_map = {
        "Medicare": "medicare",
        "Medicaid": "medicaid",
        "Blue Cross Blue Shield": "blue cross",
        "Aetna": "aetna",
        "Cigna": "cigna",
        "UnitedHealthcare": "unitedhealthcare",
        "Humana": "humana",
        "Tricare": "tricare",
    }
    found_insurers = [label for label, token in insurer_map.items() if token in lower_text]
    if "bcbs" in lower_text and "Blue Cross Blue Shield" not in found_insurers:
        found_insurers.append("Blue Cross Blue Shield")
    result.accepted_insurances = found_insurers[:8]

    if any(
        k in lower_text
        for k in (
            "prior authorization",
            "pre-authorization",
            "preauthorization",
            "precertification",
        )
    ):
        result.prior_auth_mentions = True

    for pat, label in (
        (
            r"(?:welcomes|welcome|joined our practice|joins our practice"
            r"|new physician)\b[^.]{0,90}",
            "New provider onboarding",
        ),
        (
            r"(?:new location|second office|grand opening|now open in|opening soon|expanded)"
            r"\b[^.]{0,90}",
            "Practice expansion/new location",
        ),
    ):
        for match in re.finditer(pat, text_only, flags=re.IGNORECASE):
            snippet = re.sub(r"\s+", " ", match.group(0)).strip()[:120]
            if label == "New provider onboarding" and len(result.new_provider_announcements) < 2:
                result.new_provider_announcements.append(snippet)
            elif label == "Practice expansion/new location" and len(result.expansion_signals) < 2:
                result.expansion_signals.append(snippet)

    result.text_sample = text_only[:1500]
    return result


def _merge_onsite(primary: OnsiteIntelligence, extra: OnsiteIntelligence) -> OnsiteIntelligence:
    site_root = _root_domain(urlsplit(primary.website_url).hostname)
    combined_emails = list(dict.fromkeys([*primary.emails, *extra.emails]))
    combined_emails.sort(
        key=lambda e: (
            0 if (site_root and _root_domain(e.split("@")[-1]) == site_root) else 1,
            0 if e.startswith(_PRIORITY_PREFIXES) else 1,
            len(e),
        )
    )
    combined_emails = combined_emails[:5]
    return OnsiteIntelligence(
        website_url=primary.website_url,
        reachable=primary.reachable or extra.reachable,
        site_status="ok" if (primary.reachable or extra.reachable) else primary.site_status,
        page_title=primary.page_title or extra.page_title,
        booking_cta_found=primary.booking_cta_found or extra.booking_cta_found,
        email=combined_emails[0] if combined_emails else None,
        emails=combined_emails,
        phones=list(dict.fromkeys([*primary.phones, *extra.phones]))[:5],
        fax_numbers=list(dict.fromkeys([*primary.fax_numbers, *extra.fax_numbers]))[:3],
        email_mx_valid=(
            primary.email_mx_valid
            if primary.email_mx_valid is not None
            else extra.email_mx_valid
        ),
        linkedin_url=primary.linkedin_url or extra.linkedin_url,
        facebook_url=primary.facebook_url or extra.facebook_url,
        instagram_url=primary.instagram_url or extra.instagram_url,
        twitter_url=primary.twitter_url or extra.twitter_url,
        detected_ehr=list(dict.fromkeys([*primary.detected_ehr, *extra.detected_ehr])),
        detected_portal=primary.detected_portal or extra.detected_portal,
        detected_scheduling=primary.detected_scheduling or extra.detected_scheduling,
        estimated_providers_onsite=max(
            primary.estimated_providers_onsite, extra.estimated_providers_onsite
        ),
        accepting_new_patients=(
            primary.accepting_new_patients
            if primary.accepting_new_patients is not None
            else extra.accepting_new_patients
        ),
        telehealth_available=primary.telehealth_available or extra.telehealth_available,
        billing_coding_hiring=primary.billing_coding_hiring or extra.billing_coding_hiring,
        front_desk_hiring=primary.front_desk_hiring or extra.front_desk_hiring,
        prior_auth_mentions=primary.prior_auth_mentions or extra.prior_auth_mentions,
        accepted_insurances=list(
            dict.fromkeys([*primary.accepted_insurances, *extra.accepted_insurances])
        )[:8],
        hiring_evidence=list(
            dict.fromkeys([*primary.hiring_evidence, *extra.hiring_evidence])
        )[:4],
        new_provider_announcements=list(
            dict.fromkeys([*primary.new_provider_announcements, *extra.new_provider_announcements])
        )[:3],
        expansion_signals=list(
            dict.fromkeys([*primary.expansion_signals, *extra.expansion_signals])
        )[:3],
        domain_registered_date=primary.domain_registered_date or extra.domain_registered_date,
        domain_age_days=(
            primary.domain_age_days
            if primary.domain_age_days is not None
            else extra.domain_age_days
        ),
        text_sample=f"{primary.text_sample} {extra.text_sample}".strip()[:1500],
        from_cache=primary.from_cache,
    )


def _normalize_https_url(url: str) -> str | None:
    cleaned = url.strip()
    if not cleaned:
        return None
    if cleaned.lower().startswith("http://"):
        cleaned = "https://" + cleaned[len("http://") :]
    elif not cleaned.lower().startswith("https://"):
        cleaned = "https://" + cleaned
    parsed = urlsplit(cleaned)
    if not parsed.hostname or parsed.hostname.endswith((".example.org", ".example.com")):
        return None
    query_part = f"?{parsed.query}" if parsed.query else ""
    return f"https://{parsed.netloc}{parsed.path or ''}{query_part}"


async def check_email_mx_valid(
    email: str | None,
    *,
    cache_db_path: str | None = None,
    timeout: float = 4.5,
) -> bool | None:
    """Verify domain has live MX records via DNS-over-HTTPS. Fails open as None offline."""
    if not email or "@" not in email:
        return None
    domain = email.split("@")[-1].strip().lower()
    if not domain or domain in _BLOCKED_EMAIL_DOMAINS:
        return False

    cache_key = f"mx:{domain}"
    if cache_db_path:
        cached = local_cache.get_cached_onsite(cache_db_path, cache_key)
        if cached is not None and "mx_valid" in cached:
            return cached["mx_valid"]

    doh_endpoints = (
        ("https://cloudflare-dns.com/dns-query", {"Accept": "application/dns-json"}),
        ("https://dns.google/resolve", {"Accept": "application/json"}),
    )
    try:
        eff_timeout = max(timeout, 4.5)
        client_timeout = httpx.Timeout(eff_timeout, connect=min(eff_timeout, 4.5))
        async with httpx.AsyncClient(timeout=client_timeout) as client:
            for endpoint_url, endpoint_headers in doh_endpoints:
                try:
                    resp = await outbound_guard.guarded_async_request(
                        client,
                        "GET",
                        endpoint_url,
                        params={"name": domain, "type": "MX"},
                        headers=endpoint_headers,
                    )
                except Exception:
                    continue
                if resp.status_code != 200:
                    continue
                data = resp.json()
                status_code = data.get("Status")
                answers = data.get("Answer") or []
                has_mx = any(
                    isinstance(ans, dict) and int(ans.get("type") or 0) == 15
                    for ans in answers
                )
                valid = bool(status_code == 0 and has_mx)
                if cache_db_path:
                    local_cache.set_cached_onsite(
                        cache_db_path, cache_key, {"mx_valid": valid}, ttl_hours=168
                    )
                return valid
        return None
    except Exception:
        return None


def _parse_rdap_registration(data: Any) -> tuple[str | None, int | None]:
    """Parse earliest registration date and age in days from an RDAP domain JSON payload."""
    if not isinstance(data, dict):
        return None, None
    events = data.get("events")
    if not isinstance(events, list):
        return None, None

    earliest: date | None = None
    for ev in events:
        if not isinstance(ev, dict):
            continue
        action = str(ev.get("eventAction") or "").strip().lower()
        if action not in {"registration", "registered"}:
            continue
        raw_dt = str(ev.get("eventDate") or "").strip()
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw_dt)
        if not match:
            continue
        try:
            dt = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            continue
        if dt > datetime.now(UTC).date() or dt.year < 1985:
            continue
        if earliest is None or dt < earliest:
            earliest = dt

    if earliest is None:
        return None, None
    age_days = (datetime.now(UTC).date() - earliest).days
    if age_days < 0:
        return None, None
    return earliest.isoformat(), age_days


async def check_domain_age_rdap(
    website_url: str | None,
    *,
    cache_db_path: str | None = None,
    timeout: float = 5.0,
) -> tuple[str | None, int | None]:
    """Look up domain registration date via cached RDAP JSON (https://rdap.org/domain/...)."""
    if not website_url:
        return None, None
    normalized = _normalize_https_url(website_url)
    if not normalized:
        return None, None
    root = _root_domain(urlsplit(normalized).hostname)
    if not root or "." not in root or root.endswith((".example.org", ".example.com")):
        return None, None

    cache_key = f"rdap:{root}"
    if cache_db_path:
        cached = local_cache.get_cached_onsite(cache_db_path, cache_key)
        if cached is not None and "registered_date" in cached:
            reg_str = cached.get("registered_date")
            age_val = cached.get("age_days")
            if isinstance(reg_str, str):
                try:
                    dt = date.fromisoformat(reg_str[:10])
                    days = (datetime.now(UTC).date() - dt).days
                    if days < 0 or dt.year < 1985:
                        return None, None
                    age_val = days
                except ValueError:
                    return None, None
            return reg_str, age_val if isinstance(age_val, int) and age_val >= 0 else None

    try:
        eff_timeout = max(timeout, 5.0)
        client_timeout = httpx.Timeout(eff_timeout, connect=min(eff_timeout, 4.5))
        async with httpx.AsyncClient(timeout=client_timeout, follow_redirects=True) as client:
            resp = await outbound_guard.guarded_async_request(
                client,
                "GET",
                f"https://rdap.org/domain/{root}",
                headers={"Accept": "application/rdap+json, application/json"},
            )
        if resp.status_code != 200:
            return None, None
        reg_date, age_days = _parse_rdap_registration(resp.json())
        if cache_db_path:
            local_cache.set_cached_onsite(
                cache_db_path,
                cache_key,
                {"registered_date": reg_date, "age_days": age_days},
                ttl_hours=720,
            )
        return reg_date, age_days
    except Exception:
        return None, None


def _sync_scrape_site(
    url: str,
    *,
    timeout: float = 4.0,
    cache_db_path: str | None = None,
    force_refresh: bool = False,
    ttl_hours: int = 168,
) -> OnsiteIntelligence:
    normalized = _normalize_https_url(url)
    if not normalized:
        return OnsiteIntelligence(website_url=url, reachable=False)

    cache_key = urlsplit(normalized).hostname or normalized
    if cache_db_path and not force_refresh:
        cached = local_cache.get_cached_onsite(cache_db_path, cache_key)
        if cached:
            return OnsiteIntelligence(
                website_url=cached.get("website_url", normalized),
                reachable=bool(cached.get("reachable")),
                site_status=str(
                    cached.get("site_status")
                    or ("ok" if cached.get("reachable") else "unreachable")
                ),
                page_title=cached.get("page_title"),
                booking_cta_found=bool(cached.get("booking_cta_found")),
                email=cached.get("email"),
                emails=list(cached.get("emails", [])),
                phones=list(cached.get("phones", [])),
                fax_numbers=list(cached.get("fax_numbers", [])),
                email_mx_valid=cached.get("email_mx_valid"),
                linkedin_url=cached.get("linkedin_url"),
                facebook_url=cached.get("facebook_url"),
                instagram_url=cached.get("instagram_url"),
                twitter_url=cached.get("twitter_url"),
                detected_ehr=list(cached.get("detected_ehr", [])),
                detected_portal=cached.get("detected_portal"),
                detected_scheduling=cached.get("detected_scheduling"),
                estimated_providers_onsite=int(cached.get("estimated_providers_onsite", 0)),
                accepting_new_patients=cached.get("accepting_new_patients"),
                telehealth_available=bool(cached.get("telehealth_available")),
                billing_coding_hiring=bool(cached.get("billing_coding_hiring")),
                front_desk_hiring=bool(cached.get("front_desk_hiring")),
                prior_auth_mentions=bool(cached.get("prior_auth_mentions")),
                accepted_insurances=list(cached.get("accepted_insurances", [])),
                hiring_evidence=list(cached.get("hiring_evidence", [])),
                new_provider_announcements=list(cached.get("new_provider_announcements", [])),
                expansion_signals=list(cached.get("expansion_signals", [])),
                domain_registered_date=cached.get("domain_registered_date"),
                domain_age_days=cached.get("domain_age_days"),
                text_sample=cached.get("text_sample", ""),
                from_cache=True,
            )

    try:
        client = SafeOutboundClient(timeout_seconds=timeout, max_response_bytes=1_000_000)
        resp = client.get(normalized, headers={"User-Agent": USER_AGENT})
        html = resp.body.decode("utf-8", errors="replace")
        parsed = parse_onsite_html(resp.final_url, html)

        if parsed.site_status == "challenge":
            host = urlsplit(resp.final_url).hostname or normalized
            outbound_guard.record_host_failure(
                host,
                policy=outbound_guard.get_runtime_policy(),
                status_code=403,
                reason="Bot challenge detected during pre-check",
                trip_immediately=True,
            )
            if cache_db_path:
                local_cache.set_cached_onsite(
                    cache_db_path, cache_key, asdict(parsed), ttl_hours=ttl_hours
                )
            return parsed

        # Follow up to 3 contact/provider subpages only after lightweight pre-check succeeds
        subpages = find_subpage_urls(resp.final_url, html, limit=3)
        for sub_url in subpages:
            try:
                c_resp = client.get(sub_url, headers={"User-Agent": USER_AGENT})
                c_html = c_resp.body.decode("utf-8", errors="replace")
                parsed = _merge_onsite(parsed, parse_onsite_html(c_resp.final_url, c_html))
                if parsed.email and parsed.estimated_providers_onsite >= 2:
                    break
            except Exception:
                continue

        if cache_db_path:
            local_cache.set_cached_onsite(
                cache_db_path, cache_key, asdict(parsed), ttl_hours=ttl_hours
            )
        return parsed
    except OutboundFetchError as exc:
        logger.debug("Onsite scrape skipped for %s: %s", normalized, exc)
        st = "blocked" if exc.status_code in {403, 429} else "unreachable"
        return OnsiteIntelligence(website_url=normalized, reachable=False, site_status=st)
    except Exception as exc:
        logger.debug("Onsite scrape skipped for %s: %s", normalized, type(exc).__name__)
        return OnsiteIntelligence(
            website_url=normalized, reachable=False, site_status="unreachable"
        )


async def scrape_onsite_website(
    url: str,
    *,
    timeout: float = 4.0,
    cache_db_path: str | None = None,
    force_refresh: bool = False,
    ttl_hours: int = 168,
) -> OnsiteIntelligence:
    """Safely fetch and parse a practice website with domain caching and MX DNS check."""
    try:
        parsed = await asyncio.wait_for(
            asyncio.to_thread(
                _sync_scrape_site,
                url,
                timeout=min(timeout, 6.0),
                cache_db_path=cache_db_path,
                force_refresh=force_refresh,
                ttl_hours=ttl_hours,
            ),
            timeout=max(min(timeout + 3.0, 9.0), 2.0),
        )
    except TimeoutError:
        return OnsiteIntelligence(website_url=url, reachable=False, site_status="timeout")
    if parsed.email and parsed.email_mx_valid is None:
        try:
            mx_valid = await asyncio.wait_for(
                check_email_mx_valid(parsed.email, cache_db_path=cache_db_path, timeout=3.5),
                timeout=4.0,
            )
        except TimeoutError:
            mx_valid = None
        parsed.email_mx_valid = mx_valid
        if cache_db_path and mx_valid is not None:
            orig_key = urlsplit(_normalize_https_url(url) or url).hostname or url
            local_cache.set_cached_onsite(
                cache_db_path, orig_key, asdict(parsed), ttl_hours=ttl_hours
            )
    return parsed
