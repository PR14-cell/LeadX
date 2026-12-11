"""Lead qualification helpers focusing on direct connectivity, clinic size, and recency."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Literal

PhoneType = Literal["direct_local", "toll_free", "likely_ivr", "unknown"]
WebsiteFootprint = Literal["none", "minimal_booking", "full_site"]

DEFAULT_CORPORATE_CHAIN_KEYWORDS: tuple[str, ...] = (
    "Concentra",
    "GoHealth",
    "CityMD",
    "FastMed",
    "AFC",
    "American Family Care",
    "Advocate",
    "OSF",
    "Aspen Dental",
    "Heartland Dental",
    "Pacific Dental",
    "MinuteClinic",
    "CVS",
    "Walgreens",
    "Optum",
    "One Medical",
    "VillageMD",
    "Carbon Health",
    "MedExpress",
    "NextCare",
    "Physicians Immediate Care",
    "Kaiser Permanente",
    "HCA",
    "Northwestern Medicine",
    "Ascension",
    "CommonSpirit",
    "Dignity Health",
    "Baylor Scott",
)

_MINIMAL_BOOKING_HOSTS = (
    "linktr.ee",
    "linktree.com",
    "zocdoc.com",
    "calendly.com",
    "acuityscheduling.com",
    "square.site",
    "squareup.com",
    "wixsite.com",
    "weebly.com",
    "facebook.com",
    "instagram.com",
    "vagaro.com",
    "janeapp.com",
    "simplepractice.com",
    "setmore.com",
    "booksy.com",
    "solvhealth.com",
    "healthgrades.com",
)

_TOLL_FREE_PREFIXES = {"800", "888", "877", "866", "855", "844", "833"}

_IVR_TEXT_HINTS = (
    "press 1",
    "press 2",
    "press 0",
    "dial extension",
    "ext.",
    "phone tree",
    "automated system",
    "automated attendant",
    "auto attendant",
    "central scheduling",
    "call center",
    "patient scheduling center",
    "hospital operator",
    "switchboard",
    "toll-free",
    "toll free",
)

_DIRECT_TEXT_HINTS = (
    "direct line",
    "direct phone",
    "call us directly",
    "reach us directly",
    "front desk",
    "text us",
    "sms",
    "same-day",
    "walk-in",
)


def classify_phone_type(
    phone: str | None,
    *,
    website_text: str = "",
    users_count: int = 1,
) -> tuple[PhoneType, str]:
    """Classify a clinic phone number as direct local vs. toll-free / likely IVR."""
    clean_phone = (phone or "").strip()
    digits = re.sub(r"\D", "", clean_phone)
    corpus = website_text.lower()

    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]

    if len(digits) >= 10:
        area = digits[:3]
        if area in _TOLL_FREE_PREFIXES:
            return "toll_free", f"Toll-free prefix ({area})"

    if any(hint in corpus for hint in _IVR_TEXT_HINTS):
        return "likely_ivr", "Website text mentions automated menu or central call center"

    if re.search(r"(?:\bext\.?\s*\d{2,5}|x\d{3,5})\b", clean_phone.lower()):
        return "likely_ivr", "Listed number includes automated extension"

    if not digits or len(digits) < 7:
        return "unknown", "No phone number listed"

    if any(hint in corpus for hint in _DIRECT_TEXT_HINTS):
        return "direct_local", "Direct clinic line signaled onsite"

    if users_count <= 5:
        return "direct_local", "Local office line at small practice"

    return "direct_local", "Direct local number"


def classify_website_footprint(website_url: str | None) -> tuple[WebsiteFootprint, str]:
    """Classify clinic web presence as missing, minimal/booking-only, or full dedicated site."""
    raw = (website_url or "").strip()
    if not raw or not re.match(r"^https?://", raw, re.IGNORECASE):
        return "none", "No website listed"
    lowered = raw.lower()
    if ".example.org" in lowered or ".example.com" in lowered:
        return "none", "No live website verified"
    for host in _MINIMAL_BOOKING_HOSTS:
        if host in lowered:
            return "minimal_booking", f"Minimal or booking link ({host})"
    return "full_site", "Dedicated clinic website"


def match_corporate_chain(
    facility_name: str,
    *,
    legal_name: str | None = None,
    website_url: str | None = None,
    extra_keywords: list[str] | None = None,
) -> str | None:
    """Return matched corporate/chain brand name if practice appears part of a large chain."""
    combined = list(DEFAULT_CORPORATE_CHAIN_KEYWORDS) + (extra_keywords or [])
    keywords = [k.strip() for k in combined if k and k.strip()]
    haystack = " ".join(
        part for part in [facility_name, legal_name or "", website_url or ""] if part
    )
    if not haystack:
        return None
    for brand in keywords:
        # Short acronyms (<=4 chars) match whole words only to avoid false positives
        if len(brand) <= 4 and brand.isalnum():
            pattern = re.compile(rf"\b{re.escape(brand)}\b", re.IGNORECASE)
        else:
            pattern = re.compile(re.escape(brand), re.IGNORECASE)
        if pattern.search(haystack):
            return brand
    return None


def assess_clinic_recency(
    enumeration_date: str | None,
    *,
    reviews_count: int | None = None,
    users_count: int = 1,
    website_footprint: WebsiteFootprint | None = None,
    domain_age_days: int | None = None,
) -> tuple[bool, int | None, str | None]:
    """Identify new clinics via NPI enumeration date, new domain age, or low reviews."""
    parsed_enum_year: int | None = None
    if enumeration_date:
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})", enumeration_date.strip())
        if match:
            try:
                enum_dt = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                parsed_enum_year = enum_dt.year
                age_days = (datetime.now(UTC).date() - enum_dt).days
                if age_days <= 365:
                    return True, enum_dt.year, f"New clinic (NPI {enum_dt.year})"
                if age_days <= 1095:
                    return True, enum_dt.year, f"Recent clinic (NPI {enum_dt.year})"
                if (
                    age_days <= 1825
                    and (reviews_count is None or reviews_count <= 20)
                    and users_count <= 5
                ):
                    return True, enum_dt.year, f"Recent small clinic (NPI {enum_dt.year})"
            except ValueError:
                pass

    # Brand-new clinic domains (< 1-2y) show newly launched clinics even if NPI-1 is older
    if domain_age_days is not None:
        if domain_age_days <= 365:
            return True, parsed_enum_year, "Brand-new domain (<1y)"
        if domain_age_days <= 730 and users_count <= 5:
            return True, parsed_enum_year, "Recent domain (<2y)"

    if parsed_enum_year is not None:
        return False, parsed_enum_year, None

    if reviews_count is None and users_count <= 5:
        return True, None, "No Google reviews yet (likely new)"

    if reviews_count is not None and 0 <= reviews_count <= 20 and users_count <= 5:
        label = (
            "0 reviews (likely new)"
            if reviews_count == 0
            else f"Early clinic ({reviews_count} reviews)"
        )
        return True, None, label

    if website_footprint in {"none", "minimal_booking"} and users_count <= 5:
        return True, None, "Minimal web footprint (likely new)"

    return False, None, None


def compute_conversion_priority(
    *,
    priority_mode: Literal["new_direct", "balanced", "enterprise"],
    users_count: int,
    phone_type: PhoneType,
    is_newly_opened: bool,
    enum_year: int | None,
    recency_note: str | None,
    has_npi: bool,
    has_phone: bool,
    has_email: bool,
    email_mx_valid: bool | None,
    has_website: bool,
    rating: float | None,
    verified_externals: int,
    reviews_count: int | None = None,
    website_footprint: WebsiteFootprint | None = None,
    address_provider_density: int = 1,
    domain_age_days: int | None = None,
) -> tuple[float, list[str]]:
    """Calculate conversion priority score and readable badges matching priority mode."""
    reasons: list[str] = []

    if priority_mode == "enterprise":
        score = 45.0
        if has_npi:
            score += 16.0
        if users_count >= 16:
            score += 18.0
            reasons.append(f"Large group ({users_count} users)")
        elif users_count >= 6:
            score += 12.0
            reasons.append(f"Mid-size practice ({users_count} users)")
        if has_phone:
            score += 8.0
        if has_website:
            score += 6.0
        if has_email:
            score += 5.0
        if rating and rating >= 4.0:
            score += 5.0
        return round(min(98.0, score), 1), reasons

    if priority_mode == "balanced":
        score = 45.0
        if has_npi:
            score += 16.0
        if has_phone:
            score += 10.0
        if phone_type == "direct_local":
            score += 5.0
            reasons.append("Direct local number")
        elif phone_type in {"toll_free", "likely_ivr"}:
            score -= 5.0
            reasons.append("IVR / toll-free line")
        if rating and rating >= 4.0:
            score += 7.0
        if has_website:
            score += 6.0
        if has_email:
            score += 6.0
        if users_count >= 5:
            score += 5.0
        if is_newly_opened and recency_note:
            score += 4.0
            reasons.append(recency_note)
        return round(max(10.0, min(98.0, score)), 1), reasons

    # Default "new_direct": prioritize newly opened, independent clinics with direct local numbers
    score = 38.0

    # 1. Smaller clinic scale bonus
    if users_count <= 2:
        score += 16.0
        unit = "user" if users_count == 1 else "users"
        reasons.append(f"Small practice ({users_count} {unit})")
    elif users_count <= 5:
        score += 14.0
        reasons.append(f"Small practice ({users_count} users)")
    elif users_count <= 15:
        score += 5.0
    else:
        score -= 4.0

    # 2. Direct line vs IVR penalty/bonus
    if phone_type == "direct_local":
        bonus = 18.0 if users_count <= 5 else 11.0
        score += bonus
        reasons.append("Direct local number")
    elif phone_type == "likely_ivr":
        score -= 10.0
        reasons.append("Likely IVR / phone tree")
    elif phone_type == "toll_free":
        score -= 12.0
        reasons.append("Toll-free / call-center")

    # 3. Newly opened / recently enumerated clinic bonus
    if is_newly_opened:
        current_year = datetime.now(UTC).year
        if enum_year and enum_year >= current_year - 1:
            score += 14.0
        elif enum_year and enum_year >= current_year - 3:
            score += 10.0
        elif enum_year:
            score += 5.0
        else:
            score += 7.0
        if recency_note and recency_note not in reasons:
            reasons.append(recency_note)

    if domain_age_days is not None and domain_age_days <= 365:
        score += 8.0
        if not any("domain" in r.lower() for r in reasons):
            reasons.append("New domain (<1y)")
    elif domain_age_days is not None and domain_age_days <= 730:
        score += 4.0
        if not any("domain" in r.lower() for r in reasons):
            reasons.append("Recent domain (<2y)")

    # 4. Low/no Google review count bonus (positive signal for brand-new/unsaturated clinics)
    if reviews_count is None or reviews_count == 0:
        score += 8.0
        if not any("review" in r.lower() for r in reasons):
            reasons.append("No reviews yet (low saturation)")
    elif 1 <= reviews_count <= 20:
        score += 7.0
        if not any("review" in r.lower() for r in reasons):
            reasons.append(f"Low reviews ({reviews_count})")
    elif reviews_count > 100:
        score -= 4.0

    # 5. Low address density & minimal web footprint signals
    if address_provider_density <= 2:
        score += 4.0
    elif address_provider_density >= 10:
        score -= 5.0
        reasons.append(f"Dense plaza ({address_provider_density} at address)")

    effective_footprint = website_footprint or ("full_site" if has_website else "none")
    if effective_footprint == "minimal_booking" and users_count <= 5:
        score += 4.0
        reasons.append("Minimal / booking-only site")
    elif effective_footprint == "none" and users_count <= 5:
        score += 3.0
        reasons.append("No dedicated site yet")
    elif has_website:
        score += 3.0

    # 6. Data reachability & verification quality
    if has_npi:
        score += 6.0
    if has_email:
        score += 5.0
        if email_mx_valid:
            score += 2.0
    if verified_externals > 0:
        score += min(3.0, verified_externals * 1.2)

    return round(max(10.0, min(98.0, score)), 1), reasons
