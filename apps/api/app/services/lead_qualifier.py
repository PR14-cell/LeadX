"""Lead qualification helpers focusing on direct connectivity, clinic size, and recency."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Literal

PhoneType = Literal["direct_local", "toll_free", "likely_ivr", "unknown"]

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


def assess_clinic_recency(
    enumeration_date: str | None,
    *,
    reviews_count: int | None = None,
    users_count: int = 1,
) -> tuple[bool, int | None, str | None]:
    """Identify newly opened clinics using CMS NPI enumeration date or low review footprint."""
    if enumeration_date:
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})", enumeration_date.strip())
        if match:
            try:
                enum_dt = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
                age_days = (datetime.now(UTC).date() - enum_dt).days
                if age_days <= 365:
                    return True, enum_dt.year, f"New clinic (NPI {enum_dt.year})"
                if age_days <= 1095:
                    return True, enum_dt.year, f"Recent clinic (NPI {enum_dt.year})"
                return False, enum_dt.year, None
            except ValueError:
                pass

    if reviews_count is not None and 0 <= reviews_count <= 25 and users_count <= 5:
        return True, None, f"Likely new practice ({reviews_count} reviews)"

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

    # Default "new_direct": prioritize newly opened, smaller clinics with direct local numbers
    score = 40.0

    # 1. Smaller clinic scale bonus
    if users_count <= 2:
        score += 16.0
        unit = "user" if users_count == 1 else "users"
        reasons.append(f"Small practice ({users_count} {unit})")
    elif users_count <= 5:
        score += 14.0
        reasons.append(f"Small practice ({users_count} users)")
    elif users_count <= 15:
        score += 7.0
    else:
        score += 1.0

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
        elif enum_year:
            score += 10.0
        else:
            score += 7.0
        if recency_note:
            reasons.append(recency_note)

    # 4. Data reachability & verification quality
    if has_npi:
        score += 8.0
    if has_email:
        score += 6.0
        if email_mx_valid:
            score += 2.0
    if has_website:
        score += 4.0
    if verified_externals > 0:
        score += min(4.0, verified_externals * 1.5)

    return round(max(10.0, min(98.0, score)), 1), reasons
