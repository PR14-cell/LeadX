"""Evidence-based phone, recency, ownership, RCM opportunity, and verification intelligence."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal

PhoneType = Literal[
    "verified_direct",
    "likely_direct",
    "main_reception",
    "shared_reception",
    "centralized_scheduling",
    "likely_ivr",
    "toll_free",
    "fax",
    "unknown",
]
WebsiteFootprint = Literal["none", "minimal_booking", "full_site"]
OwnershipType = Literal[
    "solo_independent",
    "small_group_independent",
    "corporate_chain",
    "hospital_health_system",
    "pe_backed_mso",
    "unknown",
]
RecencyConfidence = Literal["confirmed", "estimated", "unknown"]
ReviewSignalStatus = Literal["unknown", "zero_verified", "low", "established"]

SOURCE_RELIABILITY_WEIGHTS: dict[str, float] = {
    "CMS NPI Registry": 0.95,
    "CMS NPPES NPI Registry": 0.95,
    "CMS Care Compare": 0.90,
    "UK CQC Directory": 0.90,
    "Google Maps Places API": 0.85,
    "RDAP Domain Registry": 0.85,
    "Onsite Website Scraper": 0.80,
    "Cloudflare DoH MX": 0.85,
    "Bing Search": 0.55,
    "DuckDuckGo Search": 0.50,
    "Directory Index": 0.55,
    "AI Verification": 0.65,
}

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

_CENTRALIZED_SCHEDULING_HINTS = (
    "central scheduling",
    "centralized scheduling",
    "patient scheduling center",
    "appointments department",
    "appointment center",
    "central intake",
    "regional scheduling",
    "central call center",
)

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
    "call center",
    "hospital operator",
    "switchboard",
    "toll-free",
    "toll free",
)

_VERIFIED_DIRECT_TEXT_HINTS = (
    "direct line",
    "direct phone",
    "direct number",
    "call us directly",
    "reach us directly",
    "physician direct",
    "doctor direct",
)

_HOSPITAL_SYSTEM_HINTS = (
    "hospital",
    "health system",
    "medical system",
    "university medical",
    "regional medical center",
    "veterans affairs",
    "foundation",
)

_PE_MSO_HINTS = (
    "management services",
    "mso",
    "holdings",
    "equity",
    "practice partners",
    "physician partners",
    "care partners",
)


@dataclass
class PhoneClassification:
    phone_type: PhoneType
    confidence: float
    note: str


@dataclass
class RecencyAssessment:
    provider_npi_enumeration_date: str | None = None
    organization_npi_enumeration_date: str | None = None
    domain_registered_date: str | None = None
    domain_age_days: int | None = None
    confirmed_opening_date: str | None = None
    estimated_opening_period: str | None = None
    recency_confidence: RecencyConfidence = "unknown"
    is_newly_opened: bool = False
    enum_year: int | None = None
    recency_note: str | None = None
    rejected_anomalies: list[dict[str, Any]] = field(default_factory=list)


def classify_review_signal(
    reviews_count: int | None, *, google_maps_matched: bool = True
) -> ReviewSignalStatus:
    """Keep missing Google reviews strictly distinct from verified 0-review listings."""
    if reviews_count is None or reviews_count < 0:
        return "unknown"
    if reviews_count == 0:
        return "zero_verified" if google_maps_matched else "unknown"
    if reviews_count <= 20:
        return "low"
    return "established"


def parse_valid_past_date(
    raw_date: str | None, *, field_label: str = "date", min_year: int = 1900
) -> tuple[date | None, int | None, dict[str, Any] | None]:
    """Validate YYYY-MM-DD past dates, rejecting future dates and negative ages."""
    if not raw_date or not isinstance(raw_date, str):
        return None, None, None
    match = re.match(r"(\d{4})-(\d{2})-(\d{2})", raw_date.strip())
    if not match:
        return None, None, None
    try:
        parsed = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return None, None, {
            "field_name": field_label,
            "issue_type": "invalid_date",
            "details": {"raw_value": raw_date, "reason": "Calendar date is invalid"},
        }

    today = datetime.now(UTC).date()
    age_days = (today - parsed).days
    if age_days < 0 or parsed > today:
        return None, None, {
            "field_name": field_label,
            "issue_type": "future_date_rejected",
            "details": {
                "raw_value": parsed.isoformat(),
                "reference_date": today.isoformat(),
                "reason": "Date is in the future and was excluded from recency scoring",
            },
        }
    if parsed.year < min_year:
        return None, None, {
            "field_name": field_label,
            "issue_type": "implausible_historical_date",
            "details": {"raw_value": parsed.isoformat(), "reason": f"Year < {min_year}"},
        }
    return parsed, age_days, None


def classify_phone_intelligence(
    phone: str | None,
    *,
    website_text: str = "",
    users_count: int = 1,
    phone_shared_count: int = 1,
    address_provider_density: int = 1,
    onsite_phone_matched: bool = False,
    sources_corroborated: int = 0,
    is_chain: bool = False,
    is_solo_npi: bool = False,
    is_fax: bool = False,
) -> PhoneClassification:
    """Evidence-based phone classification; local format alone never gives verified_direct."""
    clean_phone = (phone or "").strip()
    digits = re.sub(r"\D", "", clean_phone)
    corpus = (website_text or "").lower()

    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]

    if not digits or len(digits) < 7:
        return PhoneClassification("unknown", 0.0, "No valid phone number listed")

    if is_fax or re.search(r"\b(?:fax|facsimile)\b", clean_phone.lower()):
        return PhoneClassification("fax", 0.90, "Identified as clinic fax line")

    if len(digits) >= 10:
        formatted_tail = digits[-4:]
        if re.search(
            rf"(?:fax|facsimile)\s*[:#\-]?\s*(?:\+?1[-.\s]?)?\(?\d{{0,3}}\)?[-.\s]*\d{{0,3}}[-.\s]*{formatted_tail}",
            corpus,
        ):
            return PhoneClassification(
                "fax",
                0.85,
                "Number appears as a fax line on the practice website",
            )

    if len(digits) >= 10 and digits[:3] in _TOLL_FREE_PREFIXES:
        return PhoneClassification("toll_free", 0.95, f"Toll-free prefix ({digits[:3]})")
    if digits.startswith(("0800", "0808", "1800")):
        return PhoneClassification("toll_free", 0.90, "Toll-free international prefix")

    if any(hint in corpus for hint in _CENTRALIZED_SCHEDULING_HINTS):
        return PhoneClassification(
            "centralized_scheduling",
            0.85,
            "Centralized scheduling or multi-clinic call center detected onsite",
        )

    if any(hint in corpus for hint in _IVR_TEXT_HINTS):
        return PhoneClassification(
            "likely_ivr",
            0.85,
            "Website text indicates automated phone tree or switchboard",
        )

    if re.search(r"(?:\bext\.?\s*\d{2,5}|x\d{3,5})\b", clean_phone.lower()):
        return PhoneClassification(
            "likely_ivr",
            0.85,
            "Phone number includes automated extension",
        )

    if phone_shared_count > 1:
        return PhoneClassification(
            "shared_reception",
            0.75,
            f"Phone number shared across {phone_shared_count} registry/clinic records",
        )

    has_direct_text_cue = any(hint in corpus for hint in _VERIFIED_DIRECT_TEXT_HINTS)
    if not is_chain and (
        has_direct_text_cue
        or (
            onsite_phone_matched
            and users_count <= 5
            and (is_solo_npi or sources_corroborated >= 3)
        )
    ):
        return PhoneClassification(
            "verified_direct",
            0.90,
            "Direct clinic line verified via onsite text or 3-source solo practice match",
        )

    if (
        not is_chain
        and address_provider_density <= 2
        and users_count <= 2
        and (is_solo_npi or sources_corroborated >= 2)
    ):
        return PhoneClassification(
            "likely_direct",
            0.65,
            "Solo/2-provider independent practice line (direct reach unconfirmed onsite)",
        )

    if address_provider_density >= 6:
        return PhoneClassification(
            "shared_reception",
            0.60,
            f"Multi-suite medical address ({address_provider_density} providers at address)",
        )

    return PhoneClassification(
        "main_reception",
        0.50,
        "Standard local main reception number (direct-line evidence absent)",
    )


def classify_phone_type(
    phone: str | None,
    *,
    website_text: str = "",
    users_count: int = 1,
    phone_shared_count: int = 1,
    address_provider_density: int = 1,
    onsite_phone_matched: bool = False,
    sources_corroborated: int = 0,
    is_chain: bool = False,
    is_solo_npi: bool = False,
    is_fax: bool = False,
) -> tuple[PhoneType, str]:
    """Compatibility tuple wrapper returning (phone_type, explanation)."""
    res = classify_phone_intelligence(
        phone,
        website_text=website_text,
        users_count=users_count,
        phone_shared_count=phone_shared_count,
        address_provider_density=address_provider_density,
        onsite_phone_matched=onsite_phone_matched,
        sources_corroborated=sources_corroborated,
        is_chain=is_chain,
        is_solo_npi=is_solo_npi,
        is_fax=is_fax,
    )
    return res.phone_type, res.note


def is_direct_phone_type(phone_type: str | None) -> bool:
    return phone_type in {"verified_direct", "likely_direct", "direct_local"}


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
        if len(brand) <= 4 and brand.isalnum():
            pattern = re.compile(rf"\b{re.escape(brand)}\b", re.IGNORECASE)
        else:
            pattern = re.compile(re.escape(brand), re.IGNORECASE)
        if pattern.search(haystack):
            return brand
    return None


def classify_practice_ownership(
    facility_name: str,
    *,
    legal_name: str | None = None,
    website_url: str | None = None,
    users_count: int = 1,
    shared_director_count: int = 1,
    chain_matched: str | None = None,
    website_text: str = "",
) -> tuple[OwnershipType, str]:
    """Classify practice ownership structure cleanly for RCM vs enterprise targeting."""
    if chain_matched:
        return "corporate_chain", f"Matched corporate/franchise brand ({chain_matched})"

    corpus = " ".join(
        part for part in [facility_name, legal_name or "", website_url or "", website_text] if part
    ).lower()
    if any(hint in corpus for hint in _HOSPITAL_SYSTEM_HINTS):
        return "hospital_health_system", "Hospital or regional health system affiliation signaled"
    if shared_director_count >= 3 or any(hint in corpus for hint in _PE_MSO_HINTS):
        return "pe_backed_mso", "Multi-entity management or shared-director group indicators"
    if users_count <= 2:
        return "solo_independent", f"Independent solo/micro clinic ({users_count} provider)"
    if users_count <= 10:
        return "small_group_independent", f"Independent small group ({users_count} providers)"
    if users_count >= 16:
        return "corporate_chain", f"Large multi-provider group ({users_count} providers)"
    return "small_group_independent", f"Mid-sized independent practice ({users_count} providers)"


def assess_practice_recency(
    *,
    provider_npi_date: str | None = None,
    organization_npi_date: str | None = None,
    domain_registered_date: str | None = None,
    confirmed_opening_date: str | None = None,
    reviews_count: int | None = None,
    google_maps_matched: bool = False,
    users_count: int = 1,
    website_footprint: WebsiteFootprint | None = None,
) -> RecencyAssessment:
    """Separate confirmed vs estimated opening dates and reject future dates/unknown reviews."""
    anomalies: list[dict[str, Any]] = []

    org_dt, org_age, org_err = parse_valid_past_date(
        organization_npi_date, field_label="organization_npi_enumeration_date", min_year=2005
    )
    if org_err:
        anomalies.append(org_err)

    prov_dt, prov_age, prov_err = parse_valid_past_date(
        provider_npi_date, field_label="provider_npi_enumeration_date", min_year=2005
    )
    if prov_err:
        anomalies.append(prov_err)

    dom_dt, dom_age, dom_err = parse_valid_past_date(
        domain_registered_date, field_label="domain_registered_date", min_year=1985
    )
    if dom_err:
        anomalies.append(dom_err)

    conf_dt, conf_age, conf_err = parse_valid_past_date(
        confirmed_opening_date, field_label="confirmed_opening_date", min_year=1950
    )
    if conf_err:
        anomalies.append(conf_err)

    valid_org_str = org_dt.isoformat() if org_dt else None
    valid_prov_str = prov_dt.isoformat() if prov_dt else None
    valid_dom_str = dom_dt.isoformat() if dom_dt else None
    review_state = classify_review_signal(reviews_count, google_maps_matched=google_maps_matched)

    # Confirmed recency requires valid non-future confirmed opening date or Org NPI-2 date
    if conf_dt is not None and conf_age is not None:
        new_flag = conf_age <= 1095 or (
            conf_age <= 1825 and review_state in {"zero_verified", "low"} and users_count <= 5
        )
        return RecencyAssessment(
            provider_npi_enumeration_date=valid_prov_str,
            organization_npi_enumeration_date=valid_org_str,
            domain_registered_date=valid_dom_str,
            domain_age_days=dom_age,
            confirmed_opening_date=conf_dt.isoformat(),
            estimated_opening_period=f"{conf_dt.year} (Confirmed opening)",
            recency_confidence="confirmed",
            is_newly_opened=new_flag,
            enum_year=conf_dt.year,
            recency_note=f"Confirmed opening {conf_dt.isoformat()}",
            rejected_anomalies=anomalies,
        )

    if org_dt is not None and org_age is not None:
        new_flag = org_age <= 1095 or (
            org_age <= 1825 and review_state in {"zero_verified", "low"} and users_count <= 5
        )
        note = (
            f"New org NPI ({org_dt.year})"
            if org_age <= 365
            else (f"Recent org NPI ({org_dt.year})" if new_flag else f"Org NPI since {org_dt.year}")
        )
        return RecencyAssessment(
            provider_npi_enumeration_date=valid_prov_str,
            organization_npi_enumeration_date=valid_org_str,
            domain_registered_date=valid_dom_str,
            domain_age_days=dom_age,
            confirmed_opening_date=None,
            estimated_opening_period=f"{org_dt.year} (Organization NPI-2 enumeration)",
            recency_confidence="confirmed" if new_flag else "estimated",
            is_newly_opened=new_flag,
            enum_year=org_dt.year,
            recency_note=note,
            rejected_anomalies=anomalies,
        )

    if prov_dt is not None and prov_age is not None and dom_dt is not None and dom_age is not None:
        est_year = max(prov_dt.year, dom_dt.year)
        new_flag = dom_age <= 730 or (
            prov_age <= 1095 and users_count <= 5
        )
        note = "Recent domain & provider NPI" if new_flag else None
        return RecencyAssessment(
            provider_npi_enumeration_date=valid_prov_str,
            organization_npi_enumeration_date=None,
            domain_registered_date=valid_dom_str,
            domain_age_days=dom_age,
            confirmed_opening_date=None,
            estimated_opening_period=f"~{est_year} (estimated from provider NPI + domain)",
            recency_confidence="estimated",
            is_newly_opened=new_flag,
            enum_year=prov_dt.year,
            recency_note=note,
            rejected_anomalies=anomalies,
        )

    if dom_dt is not None and dom_age is not None:
        new_flag = dom_age <= 365 or (dom_age <= 730 and users_count <= 5)
        note = (
            "Brand-new domain (<1y)"
            if dom_age <= 365
            else ("Recent domain (<2y)" if new_flag else None)
        )
        return RecencyAssessment(
            provider_npi_enumeration_date=valid_prov_str,
            organization_npi_enumeration_date=None,
            domain_registered_date=valid_dom_str,
            domain_age_days=dom_age,
            confirmed_opening_date=None,
            estimated_opening_period=f"~{dom_dt.year} (estimated from domain RDAP)",
            recency_confidence="estimated",
            is_newly_opened=new_flag,
            enum_year=dom_dt.year if new_flag else None,
            recency_note=note,
            rejected_anomalies=anomalies,
        )

    if prov_dt is not None and prov_age is not None:
        new_flag = prov_age <= 1095 or (
            prov_age <= 1825 and review_state in {"zero_verified", "low"} and users_count <= 5
        )
        note = f"Recent provider NPI ({prov_dt.year})" if new_flag else None
        return RecencyAssessment(
            provider_npi_enumeration_date=valid_prov_str,
            organization_npi_enumeration_date=None,
            domain_registered_date=None,
            domain_age_days=None,
            confirmed_opening_date=None,
            estimated_opening_period=(
                f"~{prov_dt.year} (Provider NPI-1 registration; clinic date unconfirmed)"
            ),
            recency_confidence="estimated",
            is_newly_opened=new_flag,
            enum_year=prov_dt.year,
            recency_note=note,
            rejected_anomalies=anomalies,
        )

    # IMPORTANT: Only verified 0 or 1-20 Google reviews on a live Maps match contribute here.
    # Missing reviews (review_state == "unknown") MUST stay unknown and never imply newness.
    if review_state == "zero_verified" and users_count <= 5:
        return RecencyAssessment(
            estimated_opening_period="Recent (verified 0 Google reviews)",
            recency_confidence="estimated",
            is_newly_opened=True,
            recency_note="0 Google reviews verified (low saturation)",
            rejected_anomalies=anomalies,
        )

    if review_state == "low" and users_count <= 5:
        return RecencyAssessment(
            estimated_opening_period=f"Early clinic ({reviews_count} verified reviews)",
            recency_confidence="estimated",
            is_newly_opened=True,
            recency_note=f"Early clinic ({reviews_count} reviews)",
            rejected_anomalies=anomalies,
        )

    if (
        website_footprint == "minimal_booking"
        and users_count <= 5
        and review_state != "established"
    ):
        return RecencyAssessment(
            estimated_opening_period="Minimal/booking-only footprint",
            recency_confidence="estimated",
            is_newly_opened=True,
            recency_note="Minimal booking footprint (small clinic)",
            rejected_anomalies=anomalies,
        )

    return RecencyAssessment(
        provider_npi_enumeration_date=valid_prov_str,
        organization_npi_enumeration_date=valid_org_str,
        domain_registered_date=valid_dom_str,
        domain_age_days=dom_age,
        recency_confidence="unknown",
        is_newly_opened=False,
        rejected_anomalies=anomalies,
    )


def assess_clinic_recency(
    enumeration_date: str | None,
    *,
    reviews_count: int | None = None,
    google_maps_matched: bool = False,
    users_count: int = 1,
    website_footprint: WebsiteFootprint | None = None,
    domain_age_days: int | None = None,
    is_organization: bool = False,
) -> tuple[bool, int | None, str | None]:
    """Compatibility helper wrapping assess_practice_recency with strict date/review rules."""
    dom_date_str: str | None = None
    if domain_age_days is not None and domain_age_days >= 0:
        from datetime import timedelta

        dom_date_str = (datetime.now(UTC).date() - timedelta(days=domain_age_days)).isoformat()
    res = assess_practice_recency(
        provider_npi_date=None if is_organization else enumeration_date,
        organization_npi_date=enumeration_date if is_organization else None,
        domain_registered_date=dom_date_str,
        reviews_count=reviews_count,
        google_maps_matched=(
            google_maps_matched or (reviews_count is not None and reviews_count > 0)
        ),
        users_count=users_count,
        website_footprint=website_footprint,
    )
    return res.is_newly_opened, res.enum_year, res.recency_note


def recommend_specialty_services(
    specialty: str,
    *,
    ownership_type: OwnershipType = "unknown",
    has_portal: bool = False,
    booking_cta_found: bool = False,
    detected_ehr: list[str] | None = None,
    is_newly_opened: bool = False,
    users_count: int = 1,
) -> list[str]:
    """Generate concrete specialty-tailored RCM & practice growth service recommendations."""
    spec = (specialty or "").lower()
    recs: list[str] = []

    if is_newly_opened:
        recs.append("New-clinic payer credentialing & clearinghouse enrollment")

    if any(k in spec for k in ("gastro", "endoscop", "hepatol", "gi ")):
        recs.append(
            "GI/endoscopy ASC procedure coding, prior authorization & anesthesia billing automation"
        )
    elif any(k in spec for k in ("urol",)):
        recs.append("Urology specialty biologic prior-auth workflows & surgical coding recovery")
    elif any(k in spec for k in ("cardio", "ortho", "radiol", "surgery", "pain")):
        recs.append("Prior authorization automation & high-dollar procedure coding audit")
    elif any(k in spec for k in ("dent", "orthodon", "endodon")):
        recs.append("Automated dental benefit verification & treatment plan billing")
    elif any(k in spec for k in ("derm", "medspa", "plastic", "aesthet")):
        recs.append("Hybrid insurance/cosmetic RCM & self-pay membership workflows")
    elif any(k in spec for k in ("primary", "family", "internal", "pediat")):
        recs.append("Preventive/CCM/AWV capture & denial-reduction coding workflows")
    elif any(k in spec for k in ("psych", "mental", "behavior", "therapy", "physical")):
        recs.append("Recurring session eligibility checks & telehealth parity billing")
    elif "urgent" in spec:
        recs.append("High-volume point-of-service eligibility & walk-in claim scrubbing")
    else:
        recs.append("Outsourced RCM claim scrubbing & denial follow-up")

    if not booking_cta_found:
        recs.append("Online self-scheduling & intake modernization")
    if not has_portal:
        recs.append("Digital patient statements & portal payment collection")
    if detected_ehr and len(detected_ehr) > 0 and ownership_type in {
        "solo_independent",
        "small_group_independent",
    }:
        recs.append(f"{detected_ehr[0]} revenue-cycle integration & AR recovery")
    elif users_count >= 10:
        recs.append("Multi-provider payer contract benchmarking & AR analytics")

    return list(dict.fromkeys(recs))[:4]


def compute_source_reliability_score(
    sources_scraped: list[str],
    external_verified_sources: list[str] | None = None,
) -> float:
    """Compute weighted reliability confidence (0.0-1.0) across contributing sources."""
    weights: list[float] = []
    for src in sources_scraped:
        for known, weight in SOURCE_RELIABILITY_WEIGHTS.items():
            if known.lower() in src.lower():
                weights.append(weight)
                break
        else:
            weights.append(0.55)
    for ext in external_verified_sources or []:
        weights.append(0.75 if "website" in ext.lower() else 0.55)
    if not weights:
        return 0.0
    # Combine highest authoritative source + diminishing corroboration bonus
    peak = max(weights)
    extra = min(0.15, max(0, len(weights) - 1) * 0.04)
    return round(min(1.0, peak * 0.85 + extra), 3)


@dataclass(frozen=True)
class FiveAxisScoreResult:
    """Separate explainable LeadX V3 confidence & commercial opportunity scores."""

    identity_confidence: float
    business_existence_confidence: float
    contact_accuracy_confidence: float
    practice_independence_confidence: float
    rcm_opportunity_score: float
    verification_score: float
    overall_priority: float
    scoring_version: str
    reasons: list[str]
    score_explanations: dict[str, list[str]]


_TARGET_SPECIALTY_PLAYBOOKS = (
    "pain",
    "interventional",
    "gastro",
    "cardio",
    "ortho",
    "urolog",
)


def compute_five_axis_scores(
    *,
    priority_mode: Literal["new_direct", "balanced", "enterprise"],
    users_count: int,
    phone_type: PhoneType,
    phone_confidence: float,
    ownership_type: OwnershipType,
    recency: RecencyAssessment,
    has_npi: bool,
    npi_is_organization: bool,
    has_phone: bool,
    has_email: bool,
    email_mx_valid: bool | None,
    has_website: bool,
    site_reachable: bool,
    booking_cta_found: bool,
    has_portal: bool,
    has_ehr: bool,
    reviews_count: int | None,
    google_maps_matched: bool,
    website_footprint: WebsiteFootprint,
    address_provider_density: int,
    verified_externals: int,
    sources_reliability: float,
    business_status: str | None = None,
    discrepancies_count: int = 0,
    entity_resolution_confidence: float | None = None,
    specialty: str | None = None,
    rcm_signals: dict[str, Any] | None = None,
    activity_signals: list[str] | None = None,
    scoring_weights: dict[str, float] | None = None,
    identity_gate_threshold: float = 50.0,
    scoring_version: str = "v3.0-baseline",
) -> FiveAxisScoreResult:
    """Compute 5 separated explainable axes plus an identity-gated overall priority score."""
    id_reasons: list[str] = []
    exist_reasons: list[str] = []
    contact_reasons: list[str] = []
    indep_reasons: list[str] = []
    rcm_reasons: list[str] = []
    priority_reasons: list[str] = []

    # Axis 1: Identity Confidence (0-100)
    id_score = 24.0 + (sources_reliability * 26.0)
    if has_npi:
        id_score += 24.0 if npi_is_organization else 20.0
        id_reasons.append(
            "CMS NPPES organization NPI-2 matched"
            if npi_is_organization
            else "CMS NPPES individual NPI-1 matched"
        )
    else:
        id_reasons.append("CMS NPPES record unconfirmed")
    if google_maps_matched:
        id_score += 14.0
        id_reasons.append("Google Maps place entity matched")
    if site_reachable:
        id_score += 6.0
    if email_mx_valid:
        id_score += 5.0
    if entity_resolution_confidence is not None:
        if entity_resolution_confidence >= 0.70:
            id_score += 10.0
            id_reasons.append(
                f"Multi-signal deterministic match ({int(entity_resolution_confidence * 100)}%)"
            )
        elif entity_resolution_confidence < 0.45:
            id_score -= 10.0
            id_reasons.append("Ambiguous cross-source match confidence")
    if verified_externals > 0:
        id_score += min(8.0, verified_externals * 2.5)
        id_reasons.append(f"Corroborated by {verified_externals} external source(s)")
    if recency.rejected_anomalies:
        id_score -= min(18.0, len(recency.rejected_anomalies) * 9.0)
        id_reasons.append("Date anomaly penalized")
    if discrepancies_count > 0:
        id_score -= min(22.0, discrepancies_count * 7.0)
        id_reasons.append(f"{discrepancies_count} cross-source discrepancy flag(s)")
    if business_status == "CLOSED_PERMANENTLY":
        id_score = min(id_score, 35.0)
        id_reasons.append("Permanently closed business status")
    identity_conf = round(max(5.0, min(99.0, id_score)), 1)

    # Axis 2: Business Existence & Activity Confidence (0-100)
    exist = 28.0
    if business_status == "OPERATIONAL":
        exist += 26.0
        exist_reasons.append("Google Maps reports operational")
    elif business_status == "CLOSED_PERMANENTLY":
        exist = 8.0
        exist_reasons.append("Marked permanently closed")
    elif business_status == "CLOSED_TEMPORARILY":
        exist = 22.0
        exist_reasons.append("Temporarily closed")
    elif google_maps_matched:
        exist += 22.0
        exist_reasons.append("Listed on Google Maps")

    if site_reachable:
        exist += 20.0
        exist_reasons.append("Practice website reachable")
    elif has_website:
        exist += 7.0
        exist_reasons.append("Website listed but unverified reachability")

    if google_maps_matched and reviews_count is not None:
        exist += 10.0 if reviews_count > 0 else 6.0
    if recency.domain_age_days is not None and recency.domain_age_days >= 0:
        exist += 8.0
    if activity_signals or (rcm_signals and (
        rcm_signals.get("hiring_evidence")
        or rcm_signals.get("new_provider_announcements")
        or rcm_signals.get("expansion_signals")
    )):
        exist += 12.0
        exist_reasons.append("Recent public clinic activity observed")
    business_exist = round(max(5.0, min(99.0, exist)), 1)

    # Axis 3: Contact Accuracy Confidence (0-100)
    contact = 12.0
    if has_phone:
        contact += round(phone_confidence * 42.0, 1)
        if phone_type in {"verified_direct", "likely_direct", "main_reception"}:
            contact_reasons.append(f"{phone_type.replace('_', ' ').title()} phone evidence")
        elif phone_type == "fax":
            contact -= 24.0
            contact_reasons.append("Detected fax number (non-voice)")
        elif phone_type in {"centralized_scheduling", "likely_ivr", "toll_free"}:
            contact -= 8.0
            contact_reasons.append(f"{phone_type.replace('_', ' ').title()} routing detected")
        else:
            contact_reasons.append("Phone line role unverified")
    else:
        contact_reasons.append("No phone number observed")

    if has_email:
        if email_mx_valid:
            contact += 26.0
            contact_reasons.append("Business email verified via MX DNS")
        else:
            contact += 12.0
            contact_reasons.append("Email found (MX unverified)")
    if booking_cta_found:
        contact += 8.0
        contact_reasons.append("Online scheduling/contact CTA present")
    if site_reachable:
        contact += 8.0
    contact_conf = round(max(5.0, min(99.0, contact)), 1)

    # Axis 4: Practice Independence Confidence (0-100)
    indep_base = {
        "solo_independent": 88.0,
        "small_group_independent": 80.0,
        "independent_specialty": 74.0,
        "pe_backed_mso": 28.0,
        "corporate_chain": 10.0,
        "hospital_health_system": 10.0,
        "unknown": 54.0,
    }.get(ownership_type, 54.0)
    indep_reasons.append(f"Ownership classified as {ownership_type.replace('_', ' ')}")
    if ownership_type in {"solo_independent", "small_group_independent", "independent_specialty"}:
        if users_count <= 5:
            indep_base += 7.0
            indep_reasons.append(f"Small clinic footprint ({users_count} clinician(s))")
        elif users_count >= 20:
            indep_base -= 14.0
            indep_reasons.append("Large multi-provider roster lowers independence certainty")
    if address_provider_density >= 10:
        indep_base -= 10.0
        indep_reasons.append(
            f"Shared medical plaza ({address_provider_density} providers at street)"
        )
    practice_indep = round(max(5.0, min(99.0, indep_base)), 1)

    # Aggregate non-commercial Data Verification Score
    verification_score = round(
        max(
            5.0,
            min(99.0, identity_conf * 0.45 + business_exist * 0.25 + contact_conf * 0.30),
        ),
        1,
    )

    # Axis 5: RCM Commercial Opportunity Score (0-100, evidence-based)
    rcm = 34.0
    rcm_sigs = rcm_signals or {}
    if priority_mode == "enterprise":
        if users_count >= 16:
            rcm += 24.0
            rcm_reasons.append(f"Large multi-provider group ({users_count} providers)")
        elif users_count >= 6:
            rcm += 16.0
            rcm_reasons.append(f"Mid-size practice ({users_count} providers)")
        if has_ehr:
            rcm += 10.0
        if has_website:
            rcm += 6.0
        if has_phone:
            rcm += 8.0
    else:
        if ownership_type == "solo_independent":
            rcm += 16.0
            rcm_reasons.append("Independent solo practice")
        elif ownership_type == "small_group_independent":
            rcm += 18.0 if 2 <= users_count <= 10 else 14.0
            rcm_reasons.append(f"Independent group ({users_count} users)")
        elif ownership_type == "independent_specialty":
            rcm += 14.0
            rcm_reasons.append("Independent specialty practice")
        elif ownership_type == "pe_backed_mso":
            rcm -= 4.0
        elif ownership_type in {"corporate_chain", "hospital_health_system"}:
            rcm -= 16.0
            rcm_reasons.append("Chain/system owned")

        phone_weights: dict[str, float] = {
            "verified_direct": 16.0,
            "likely_direct": 11.0,
            "main_reception": 5.0,
            "shared_reception": -4.0,
            "centralized_scheduling": -12.0,
            "likely_ivr": -10.0,
            "toll_free": -14.0,
            "fax": -16.0,
            "unknown": -5.0,
        }
        rcm += phone_weights.get(phone_type, 0.0)
        if phone_type in {"verified_direct", "likely_direct"}:
            rcm_reasons.append(
                "Verified direct phone" if phone_type == "verified_direct" else "Likely direct line"
            )
        elif phone_type in {
            "likely_ivr",
            "centralized_scheduling",
            "toll_free",
            "shared_reception",
            "fax",
        }:
            rcm_reasons.append(phone_type.replace("_", " ").title())

        if recency.is_newly_opened:
            bonus = 16.0 if recency.recency_confidence == "confirmed" else 10.0
            rcm += bonus
            if recency.recency_note:
                rcm_reasons.append(recency.recency_note)

        review_state = classify_review_signal(
            reviews_count, google_maps_matched=google_maps_matched
        )
        if review_state == "zero_verified":
            rcm += 7.0
            rcm_reasons.append("0 verified Google reviews")
        elif review_state == "low":
            rcm += 6.0
            rcm_reasons.append(f"Low reviews ({reviews_count})")
        elif review_state == "established" and reviews_count and reviews_count > 100:
            rcm -= 4.0

        # Evidence-based operational & hiring signals (observed facts only)
        if rcm_sigs.get("billing_coding_hiring"):
            rcm += 10.0
            rcm_reasons.append("Billing/coding hiring observed")
        if rcm_sigs.get("front_desk_hiring"):
            rcm += 5.0
            rcm_reasons.append("Front-desk/intake hiring observed")
        if rcm_sigs.get("prior_auth_mentions"):
            rcm += 6.0
            rcm_reasons.append("Prior-authorization workflow complexity")
        if rcm_sigs.get("new_provider_announcements") or rcm_sigs.get("expansion_signals"):
            rcm += 7.0
            rcm_reasons.append("New provider or location expansion observed")
        if activity_signals:
            rcm += 4.0
        if specialty and any(tok in specialty.lower() for tok in _TARGET_SPECIALTY_PLAYBOOKS):
            rcm += 5.0
            rcm_reasons.append("High-complexity billing specialty")

        if not has_portal:
            rcm += 6.0
        if not booking_cta_found:
            rcm += 5.0
        if website_footprint in {"none", "minimal_booking"} and users_count <= 5:
            rcm += 4.0
            rcm_reasons.append("Minimal web/portal infrastructure")
        if address_provider_density >= 10:
            rcm -= 5.0
            rcm_reasons.append(f"Dense plaza ({address_provider_density} at address)")

    if business_status == "CLOSED_PERMANENTLY":
        rcm = min(rcm, 15.0)
    rcm_score = round(max(10.0, min(98.0, rcm)), 1)

    # Identity-gated overall lead priority (high RCM score CANNOT override weak identity!)
    w = scoring_weights or {
        "identity_weight": 0.28,
        "existence_weight": 0.16,
        "contact_weight": 0.22,
        "independence_weight": 0.14,
        "rcm_weight": 0.20,
    }
    if priority_mode == "balanced":
        raw_priority = (
            identity_conf * float(w.get("identity_weight", 0.28)) * 1.15
            + business_exist * float(w.get("existence_weight", 0.16)) * 1.05
            + contact_conf * float(w.get("contact_weight", 0.22))
            + practice_indep * float(w.get("independence_weight", 0.14)) * 0.90
            + rcm_score * float(w.get("rcm_weight", 0.20)) * 0.90
        )
    else:
        raw_priority = (
            identity_conf * float(w.get("identity_weight", 0.28))
            + business_exist * float(w.get("existence_weight", 0.16))
            + contact_conf * float(w.get("contact_weight", 0.22))
            + practice_indep * float(w.get("independence_weight", 0.14))
            + rcm_score * float(w.get("rcm_weight", 0.20))
        )
    weight_sum = (
        float(w.get("identity_weight", 0.28))
        + float(w.get("existence_weight", 0.16))
        + float(w.get("contact_weight", 0.22))
        + float(w.get("independence_weight", 0.14))
        + float(w.get("rcm_weight", 0.20))
    ) or 1.0
    normalized_priority = raw_priority / weight_sum

    if identity_conf < identity_gate_threshold:
        capped = min(normalized_priority, identity_conf * 0.90, 48.0)
        priority_reasons.append(
            f"Identity gate ({identity_conf:.0f} < {identity_gate_threshold:.0f}): "
            "low identity confidence caps overall priority"
        )
        overall_priority = round(max(10.0, capped), 1)
    else:
        span = max(1.0, 75.0 - identity_gate_threshold)
        identity_multiplier = (
            1.0
            if identity_conf >= 75.0
            else (0.85 + 0.15 * ((identity_conf - identity_gate_threshold) / span))
        )
        overall_priority = round(
            max(10.0, min(98.0, normalized_priority * identity_multiplier)), 1
        )
        priority_reasons.append(
            f"Identity-validated blend ({scoring_version}): ID {identity_conf:.0f}, "
            f"Contact {contact_conf:.0f}, RCM {rcm_score:.0f}"
        )

    all_reasons = list(dict.fromkeys([*rcm_reasons, *priority_reasons]))
    return FiveAxisScoreResult(
        identity_confidence=identity_conf,
        business_existence_confidence=business_exist,
        contact_accuracy_confidence=contact_conf,
        practice_independence_confidence=practice_indep,
        rcm_opportunity_score=rcm_score,
        verification_score=verification_score,
        overall_priority=overall_priority,
        scoring_version=scoring_version,
        reasons=all_reasons,
        score_explanations={
            "identity": id_reasons,
            "business_existence": exist_reasons,
            "contact_accuracy": contact_reasons,
            "practice_independence": indep_reasons,
            "rcm_opportunity": rcm_reasons,
            "overall_priority": priority_reasons,
        },
    )


def compute_separated_scores(
    *,
    priority_mode: Literal["new_direct", "balanced", "enterprise"],
    users_count: int,
    phone_type: PhoneType,
    phone_confidence: float,
    ownership_type: OwnershipType,
    recency: RecencyAssessment,
    has_npi: bool,
    npi_is_organization: bool,
    has_phone: bool,
    has_email: bool,
    email_mx_valid: bool | None,
    has_website: bool,
    site_reachable: bool,
    booking_cta_found: bool,
    has_portal: bool,
    has_ehr: bool,
    reviews_count: int | None,
    google_maps_matched: bool,
    website_footprint: WebsiteFootprint,
    address_provider_density: int,
    verified_externals: int,
    sources_reliability: float,
    business_status: str | None = None,
    discrepancies_count: int = 0,
) -> tuple[float, float, float, list[str]]:
    """Backwards-compatible wrapper returning (verification_score, rcm_score, composite, badges)."""
    res = compute_five_axis_scores(
        priority_mode=priority_mode,
        users_count=users_count,
        phone_type=phone_type,
        phone_confidence=phone_confidence,
        ownership_type=ownership_type,
        recency=recency,
        has_npi=has_npi,
        npi_is_organization=npi_is_organization,
        has_phone=has_phone,
        has_email=has_email,
        email_mx_valid=email_mx_valid,
        has_website=has_website,
        site_reachable=site_reachable,
        booking_cta_found=booking_cta_found,
        has_portal=has_portal,
        has_ehr=has_ehr,
        reviews_count=reviews_count,
        google_maps_matched=google_maps_matched,
        website_footprint=website_footprint,
        address_provider_density=address_provider_density,
        verified_externals=verified_externals,
        sources_reliability=sources_reliability,
        business_status=business_status,
        discrepancies_count=discrepancies_count,
    )
    return (
        res.verification_score,
        res.rcm_opportunity_score,
        res.overall_priority,
        res.reasons,
    )


def compute_conversion_priority(
    *,
    priority_mode: Literal["new_direct", "balanced", "enterprise"],
    users_count: int,
    phone_type: str,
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
    """Backwards-compatible wrapper mapping legacy inputs onto separated scores."""
    mapped_phone: PhoneType = (
        "verified_direct"
        if phone_type == "direct_local"
        else (phone_type if phone_type in {
            "verified_direct",
            "likely_direct",
            "main_reception",
            "shared_reception",
            "centralized_scheduling",
            "likely_ivr",
            "toll_free",
            "fax",
            "unknown",
        } else "unknown")  # type: ignore[assignment]
    )
    ownership: OwnershipType = (
        "solo_independent"
        if users_count <= 2
        else ("small_group_independent" if users_count <= 10 else "corporate_chain")
    )
    recency = RecencyAssessment(
        is_newly_opened=is_newly_opened,
        enum_year=enum_year,
        recency_note=recency_note,
        recency_confidence="confirmed" if (is_newly_opened and enum_year) else "unknown",
        domain_age_days=domain_age_days,
    )
    _, _, composite, reasons = compute_separated_scores(
        priority_mode=priority_mode,
        users_count=users_count,
        phone_type=mapped_phone,
        phone_confidence=0.85 if mapped_phone == "verified_direct" else 0.5,
        ownership_type=ownership,
        recency=recency,
        has_npi=has_npi,
        npi_is_organization=users_count > 1,
        has_phone=has_phone,
        has_email=has_email,
        email_mx_valid=email_mx_valid,
        has_website=has_website,
        site_reachable=has_website,
        booking_cta_found=False,
        has_portal=False,
        has_ehr=False,
        reviews_count=reviews_count,
        google_maps_matched=reviews_count is not None,
        website_footprint=website_footprint or ("full_site" if has_website else "none"),
        address_provider_density=address_provider_density,
        verified_externals=verified_externals,
        sources_reliability=0.85 if has_npi else 0.70,
    )
    return composite, reasons
