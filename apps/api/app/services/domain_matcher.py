"""Domain blocklist and weighted website/email confidence scoring for LeadX."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

WebsiteMatchStatus = Literal[
    "verified_match", "low_confidence_review", "rejected", "blocked", "none"
]

BLOCKED_DOMAIN_SUFFIXES: tuple[str, ...] = (
    ".gov",
    ".gov.uk",
    ".gov.in",
    ".gov.au",
    ".gov.cn",
    ".gov.br",
    ".mil",
    ".edu",
    ".edu.au",
    ".edu.in",
    ".ac.in",
    ".ac.uk",
    ".ac.jp",
    ".ac.nz",
    ".example",
    ".invalid",
    ".test",
    ".localhost",
)

BLOCKED_DOMAINS: frozenset[str] = frozenset(
    {
        # Placeholder / test domains
        "example.com",
        "example.org",
        "example.net",
        # Generic health portals, societies & aggregators (not first-party clinic sites)
        "orthoinfo.org",
        "webmd.com",
        "healthline.com",
        "verywellhealth.com",
        "medicalnewstoday.com",
        "drugs.com",
        "everydayhealth.com",
        "patient.info",
        "rxlist.com",
        "goodrx.com",
        "merckmanuals.com",
        "uptodate.com",
        "medlineplus.gov",
        "aafp.org",
        "aaos.org",
        "acc.org",
        "heart.org",
        "ama-assn.org",
        "aad.org",
        "ada.org",
        "cdc.gov",
        "nih.gov",
        "who.int",
        "sharecare.com",
        "castleconnolly.com",
        "usnews.com",
        "wikipedia.org",
        "wikimedia.org",
        "yelp.com",
        "healthgrades.com",
        "doximity.com",
        "vitals.com",
        "zocdoc.com",
        "npidb.org",
        "hipaaspace.com",
        "npiprofile.com",
        "nppes.cms.hhs.gov",
        "medicare.gov",
        "mapquest.com",
        "yellowpages.com",
        "whitepages.com",
        "bbb.org",
        # Major unrelated brands, airlines & travel sites
        "ana.co.jp",
        "jal.co.jp",
        "delta.com",
        "united.com",
        "aa.com",
        "southwest.com",
        "jetblue.com",
        "americanairlines.com",
        "britishairways.com",
        "lufthansa.com",
        "emirates.com",
        "expedia.com",
        "booking.com",
        "tripadvisor.com",
        "amazon.com",
        "walmart.com",
        "target.com",
        "apple.com",
        "microsoft.com",
        "google.com",
        "bing.com",
        "duckduckgo.com",
        "yahoo.com",
        "youtube.com",
        "facebook.com",
        "instagram.com",
        "linkedin.com",
        "twitter.com",
        "x.com",
        "tiktok.com",
        "reddit.com",
        "pinterest.com",
        "gstatic.com",
        "googleapis.com",
        "googleusercontent.com",
        "cloudfront.net",
        "cloudflare.com",
        "w3.org",
        "schema.org",
    }
)

_NAME_STOP_WORDS: frozenset[str] = frozenset(
    {
        "clinic",
        "medical",
        "center",
        "centre",
        "care",
        "health",
        "healthcare",
        "associates",
        "group",
        "partners",
        "institute",
        "practice",
        "physicians",
        "physician",
        "doctors",
        "hospital",
        "services",
        "advanced",
        "specialists",
        "specialty",
        "family",
        "regional",
        "national",
        "llc",
        "inc",
        "pc",
        "pllc",
        "corp",
        "ltd",
        "pa",
        "md",
        "do",
        "dds",
        "dmd",
        "dr",
        "the",
        "and",
        "for",
        "of",
    }
)

_CLINICAL_TEXT_CUES: tuple[str, ...] = (
    "clinic",
    "medical",
    "patient",
    "appointment",
    "physician",
    "doctor",
    "dr.",
    "cardiology",
    "heart",
    "orthoped",
    "dental",
    "dermatology",
    "pediatric",
    "primary care",
    "family medicine",
    "internal medicine",
    "urgent care",
    "gastroenter",
    "urology",
    "ophthalm",
    "ob/gyn",
    "gynecolog",
    "physical therapy",
    "chiropract",
    "psychiatr",
    "podiatr",
    "pain management",
    "endocrin",
    "md",
    "do,",
)

AUTO_ATTACH_THRESHOLD = 50
LOW_CONFIDENCE_THRESHOLD = 25


@dataclass
class WebsiteMatchScore:
    score: int
    status: WebsiteMatchStatus
    allow_attach: bool
    reasons: list[str] = field(default_factory=list)
    block_reason: str | None = None


def extract_host(url_or_host: str | None) -> str:
    """Return normalized lowercase hostname without leading 'www.'."""
    raw = (url_or_host or "").strip().lower()
    if not raw:
        return ""
    if "://" in raw:
        host = (urlsplit(raw).hostname or "").lower().rstrip(".")
    else:
        host = raw.split("/")[0].split("?")[0].split("#")[0].split(":")[0].rstrip(".")
    if host.startswith("www."):
        host = host[4:]
    return host


def is_blocklisted_domain(url_or_host: str | None) -> tuple[bool, str | None]:
    """Return (blocked, reason) for .gov/.edu/.ac.in, example.*, portals, or major brands."""
    host = extract_host(url_or_host)
    if not host or "." not in host:
        return True, "invalid_domain"

    # Match example.<any-tld> placeholders
    if re.match(r"^(?:[^.]+\.)*example\.[a-z]{2,}$", host):
        return True, "placeholder_example_domain"

    for suffix in BLOCKED_DOMAIN_SUFFIXES:
        if host.endswith(suffix):
            return True, f"blocked_tld:{suffix}"

    for blocked in BLOCKED_DOMAINS:
        if host == blocked or host.endswith(f".{blocked}"):
            return True, f"blocked_domain:{blocked}"

    return False, None


def is_blocklisted_email(email: str | None) -> bool:
    """Return True if an email's domain is blocklisted or invalid."""
    clean = (email or "").strip().lower()
    if "@" not in clean:
        return True
    domain = clean.split("@")[-1]
    blocked, _ = is_blocklisted_domain(domain)
    return blocked


def core_name_tokens(name: str | None) -> list[str]:
    """Extract meaningful practice-name tokens excluding generic clinical stopwords."""
    raw = re.findall(r"[a-z0-9]+", (name or "").lower())
    return [t for t in raw if len(t) >= 3 and t not in _NAME_STOP_WORDS]


def score_website_match(
    website_url: str | None,
    *,
    facility_name: str,
    phone: str | None = None,
    city: str | None = None,
    postal_code: str | None = None,
    page_title: str | None = None,
    text_sample: str | None = None,
    onsite_phones: list[str] | None = None,
    from_google_maps: bool = False,
) -> WebsiteMatchScore:
    """Compute weighted confidence score deciding whether a site/email may auto-attach."""
    if not website_url or not website_url.strip():
        return WebsiteMatchScore(score=0, status="none", allow_attach=False, reasons=[])

    blocked, block_reason = is_blocklisted_domain(website_url)
    if blocked:
        return WebsiteMatchScore(
            score=-100,
            status="blocked",
            allow_attach=False,
            reasons=[f"Blocked domain (-100): {block_reason}"],
            block_reason=block_reason,
        )

    score = 0
    reasons: list[str] = []
    host = extract_host(website_url)
    path_part = (urlsplit(website_url).path or "").lower() if "://" in website_url else ""
    compact_host_and_path = re.sub(r"[^a-z0-9]", "", f"{host}{path_part}")
    haystack = " ".join(
        part.strip() for part in (page_title or "", text_sample or "") if part and part.strip()
    ).lower()

    # 1. Exact phone match (+40)
    target_phone10 = re.sub(r"\D", "", phone or "")[-10:]
    if len(target_phone10) == 10:
        matched_phone = False
        for op in onsite_phones or []:
            if re.sub(r"\D", "", op)[-10:] == target_phone10:
                matched_phone = True
                break
        if not matched_phone and haystack:
            site_digits = re.sub(r"\D", "", haystack)
            if target_phone10 in site_digits:
                matched_phone = True
        if matched_phone:
            score += 40
            reasons.append("Exact phone match (+40)")

    # 2. City or 5-digit ZIP match (+25)
    city_clean = (city or "").strip().lower()
    zip5 = re.sub(r"\D", "", postal_code or "")[:5]
    has_city = bool(
        len(city_clean) >= 3
        and city_clean not in {"metropolitan area"}
        and re.search(rf"\b{re.escape(city_clean)}\b", f"{host.replace('-', ' ')} {haystack}")
    )
    has_zip = bool(len(zip5) == 5 and re.search(rf"\b{re.escape(zip5)}\b", haystack))
    if has_city or has_zip:
        score += 25
        loc_tag = "/".join(p for p in ("city" if has_city else "", "ZIP" if has_zip else "") if p)
        reasons.append(f"Location {loc_tag} match (+25)")

    # 3. Practice name match (+20 for strong match, +10 for partial, -15 for none)
    tokens = core_name_tokens(facility_name)
    if tokens:
        matched_host_tokens = [t for t in tokens if len(t) >= 4 and t in compact_host_and_path]
        matched_text_tokens = [
            t for t in tokens if haystack and re.search(rf"\b{re.escape(t)}\b", haystack)
        ]
        all_matched = set(matched_host_tokens) | set(matched_text_tokens)
        if len(all_matched) >= 2 or (len(tokens) == 1 and len(matched_host_tokens) == 1):
            score += 20
            reasons.append("Practice name match (+20)")
        elif len(all_matched) == 1:
            score += 10
            reasons.append("Partial name match (+10)")
        elif haystack:
            score -= 15
            reasons.append("Practice name missing on page (-15)")

    # 4. Healthcare / clinical cue (+10)
    if haystack and any(cue in haystack for cue in _CLINICAL_TEXT_CUES):
        score += 10
        reasons.append("Clinical/practice content cue (+10)")

    # 5. Google Maps first-party listing bonus (+30) when domain passed blocklist
    if from_google_maps:
        score += 30
        reasons.append("Google Maps business website (+30)")

    if score >= AUTO_ATTACH_THRESHOLD:
        return WebsiteMatchScore(
            score=score,
            status="verified_match",
            allow_attach=True,
            reasons=reasons,
        )
    if score >= LOW_CONFIDENCE_THRESHOLD:
        return WebsiteMatchScore(
            score=score,
            status="low_confidence_review",
            allow_attach=False,
            reasons=reasons,
        )
    return WebsiteMatchScore(
        score=score,
        status="rejected",
        allow_attach=False,
        reasons=reasons,
    )
