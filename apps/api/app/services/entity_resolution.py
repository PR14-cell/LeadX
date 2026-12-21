"""Multi-signal deterministic + AI-escalatable entity resolution for healthcare practices."""

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from app.schemas.npi import NPIRecord
from app.services.google_maps import GooglePlaceRecord
from app.services.normalization import normalize_domain

Disposition = Literal["merge", "ambiguous", "separate"]

_ORG_STOP_WORDS = {
    "clinic",
    "medical",
    "center",
    "centre",
    "practice",
    "health",
    "healthcare",
    "care",
    "group",
    "associates",
    "partners",
    "institute",
    "specialists",
    "specialty",
    "services",
    "llc",
    "inc",
    "pc",
    "pllc",
    "pa",
    "corp",
    "ltd",
    "md",
    "do",
    "dds",
    "dmd",
    "pharmd",
    "dr",
    "the",
    "of",
    "and",
}

_AGGREGATOR_HOSTS = {
    "zocdoc.com",
    "healthgrades.com",
    "doximity.com",
    "yelp.com",
    "facebook.com",
    "instagram.com",
    "linkedin.com",
    "calendly.com",
    "linktr.ee",
    "vitals.com",
    "webmd.com",
    "psychologytoday.com",
    "sharecare.com",
    "npino.com",
    "npidb.org",
    "google.com",
}

_STREET_SUFFIX_MAP = {
    "street": "st",
    "st": "st",
    "avenue": "ave",
    "ave": "ave",
    "road": "rd",
    "rd": "rd",
    "boulevard": "blvd",
    "blvd": "blvd",
    "drive": "dr",
    "dr": "dr",
    "lane": "ln",
    "ln": "ln",
    "court": "ct",
    "ct": "ct",
    "parkway": "pkwy",
    "pkwy": "pkwy",
    "highway": "hwy",
    "hwy": "hwy",
    "circle": "cir",
    "cir": "cir",
    "place": "pl",
    "pl": "pl",
    "north": "n",
    "south": "s",
    "east": "e",
    "west": "w",
}

_SUITE_RE = re.compile(
    r"\b(?:ste|suite|apt|apartment|unit|fl|floor|rm|room|bldg)\s*[#:\-.]?\s*([a-z0-9-]+)\b"
    r"|#\s*([a-z0-9-]+)\b",
    flags=re.IGNORECASE,
)


@dataclass(frozen=True)
class AddressParts:
    """Normalized structural components of a US/international street address."""

    street_num: str
    street_core: tuple[str, ...]
    suite: str
    city: str
    state: str
    zip5: str


@dataclass
class EntityResolutionResult:
    """Structured outcome of comparing two healthcare practice/provider records."""

    disposition: Disposition
    confidence: float
    matched_signals: list[str] = field(default_factory=list)
    conflicting_signals: list[str] = field(default_factory=list)
    needs_ai_review: bool = False
    reason: str = ""


def normalize_phone10(phone: str | None) -> str:
    """Return trailing 10 digits for North American / formatted phone comparisons."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    return digits[-10:] if len(digits) >= 7 else ""


def extract_owned_domain(url: str | None) -> str:
    """Extract normalized practice domain, ignoring directories and social aggregators."""
    host = normalize_domain(url) or ""
    if not host or host.endswith((".example.org", ".example.com")):
        return ""
    for agg in _AGGREGATOR_HOSTS:
        if host == agg or host.endswith(f".{agg}"):
            return ""
    return host


def _extract_suite(text: str) -> str:
    match = _SUITE_RE.search(text)
    if not match:
        return ""
    raw = match.group(1) or match.group(2) or ""
    return re.sub(r"[^a-z0-9]", "", raw.lower())


def parse_address_parts(
    address: str | None,
    city: str | None = None,
    state: str | None = None,
    postal_code: str | None = None,
) -> AddressParts:
    """Parse normalized street number, street core tokens, suite, city, state, and ZIP5."""
    raw = (address or "").strip()
    first_line = raw.split(",")[0].strip() if raw else ""
    # Anchor suite extraction to the street line so 'Miami, FL 33101' never parses '33101' as suite
    suite = _extract_suite(first_line)
    if not suite and "," in raw:
        parts = [p.strip() for p in raw.split(",")]
        if len(parts) >= 2 and _SUITE_RE.fullmatch(parts[1]):
            suite = _extract_suite(parts[1])
    cleaned_line = _SUITE_RE.sub(" ", first_line).lower()
    raw_tokens = re.findall(r"[a-z0-9]+", cleaned_line)

    street_num = raw_tokens[0] if raw_tokens and raw_tokens[0].isdigit() else ""
    body_tokens = raw_tokens[1:] if street_num else raw_tokens
    normalized_tokens = tuple(_STREET_SUFFIX_MAP.get(t, t) for t in body_tokens[:3])

    city_clean = re.sub(r"[^a-z0-9]", "", (city or "").lower())
    state_clean = (state or "").strip().upper()[:2]
    zip5 = re.sub(r"[^a-z0-9]", "", (postal_code or "").lower())[:5]

    if raw and (not city_clean or not state_clean or not zip5):
        zip_m = re.search(r"\b(\d{5})(?:-\d{4})?\b", raw)
        if zip_m and not zip5:
            zip5 = zip_m.group(1)
        st_m = re.search(r",\s*([A-Za-z]{2})\b", raw)
        if st_m and not state_clean:
            state_clean = st_m.group(1).upper()

    return AddressParts(
        street_num=street_num,
        street_core=normalized_tokens,
        suite=suite,
        city=city_clean,
        state=state_clean,
        zip5=zip5,
    )


def _core_org_tokens(name: str | None) -> set[str]:
    raw = re.findall(r"[a-z0-9]+", (name or "").lower())
    filtered = {t for t in raw if t not in _ORG_STOP_WORDS and len(t) > 1}
    return filtered or {t for t in raw if len(t) > 1}


def _name_tokens_match(name_a: str | None, name_b: str | None) -> tuple[bool, float]:
    tok_a = _core_org_tokens(name_a)
    tok_b = _core_org_tokens(name_b)
    if not tok_a or not tok_b:
        return False, 0.0
    if tok_a == tok_b:
        return True, 1.0
    inter = tok_a & tok_b
    union = tok_a | tok_b
    jaccard = len(inter) / max(1, len(union))
    subset_match = len(inter) >= 2 and (tok_a.issubset(tok_b) or tok_b.issubset(tok_a))
    return (jaccard >= 0.60 or subset_match), jaccard


def _compare_addresses(a: AddressParts, b: AddressParts) -> tuple[str | None, str | None]:
    """Compare two AddressParts, returning (match_signal, conflict_signal)."""
    if a.state and b.state and a.state != b.state:
        return None, "state_mismatch"

    same_geo = bool(
        (a.zip5 and b.zip5 and a.zip5 == b.zip5)
        or (a.city and b.city and a.city == b.city)
    )
    if a.street_num and b.street_num:
        if a.street_num == b.street_num:
            directional = {"n", "s", "e", "w", "ne", "nw", "se", "sw"}
            a_core = {t for t in a.street_core[:3] if t not in directional}
            b_core = {t for t in b.street_core[:3] if t not in directional}
            overlap = len(a_core & b_core) if (a_core and b_core) else 0
            if overlap >= 1 and same_geo:
                if a.suite and b.suite and a.suite != b.suite:
                    return None, "suite_mismatch"
                return "address_exact", None
            if same_geo:
                return "shared_street_number", None
        elif same_geo and a.street_core and b.street_core:
            return None, "street_number_mismatch"

    return None, None


def evaluate_place_npi_match(
    place: GooglePlaceRecord,
    rec: NPIRecord,
    *,
    onsite_providers: list[str] | None = None,
    directory_providers: list[str] | None = None,
) -> EntityResolutionResult:
    """Resolve whether a Google Maps place and a CMS NPPES record represent the same entity."""
    matched: list[str] = []
    conflicts: list[str] = []
    score = 0.0

    place_addr = parse_address_parts(
        place.formatted_address,
        city=place.city,
        state=place.state,
        postal_code=place.postal_code,
    )
    rec_addrs = [
        a
        for a in (rec.addresses or [])
        if str(a.get("address_purpose") or "").upper() != "MAILING"
    ] or (rec.addresses or [])
    rec_parts = [
        parse_address_parts(
            f"{a.get('address_1', '')} {a.get('address_2', '')}".strip(),
            city=a.get("city"),
            state=a.get("state"),
            postal_code=a.get("postal_code"),
        )
        for a in rec_addrs
    ]
    for sec in getattr(rec, "practice_locations", None) or []:
        if isinstance(sec, dict):
            rec_parts.append(
                parse_address_parts(
                    f"{sec.get('address_1', '')} {sec.get('address_2', '')}".strip(),
                    city=sec.get("city"),
                    state=sec.get("state"),
                    postal_code=sec.get("postal_code"),
                )
            )

    # Check location match across ALL registered NPPES physical locations
    best_addr_match: str | None = None
    best_addr_conflict: str | None = None
    any_state_match = False
    for rp in rec_parts:
        if not place_addr.state or not rp.state or place_addr.state == rp.state:
            any_state_match = True
        sig, conf = _compare_addresses(place_addr, rp)
        if sig == "address_exact":
            best_addr_match = "address_exact"
            best_addr_conflict = None
            break
        if sig and not best_addr_match:
            best_addr_match = sig
        if conf and conf != "state_mismatch" and not best_addr_conflict:
            best_addr_conflict = conf
        elif conf == "state_mismatch" and not best_addr_conflict:
            best_addr_conflict = conf

    if place_addr.state and rec_parts and not any_state_match:
        conflicts.append("state_mismatch")
        score -= 0.45
    elif best_addr_conflict == "suite_mismatch":
        conflicts.append("suite_mismatch")
        score -= 0.15
    elif best_addr_conflict == "street_number_mismatch":
        conflicts.append("street_number_mismatch")
        score -= 0.14
    elif best_addr_match == "address_exact":
        matched.append("address_exact")
        score += 0.34
    elif best_addr_match == "shared_street_number":
        matched.append("shared_street_number")
        score += 0.12

    # Phone comparison against all NPI location phone numbers
    place_phone = normalize_phone10(place.phone)
    rec_phones = {
        normalize_phone10(a.get("telephone_number"))
        for a in rec_addrs
        if normalize_phone10(a.get("telephone_number"))
    }
    if place_phone and rec_phones:
        if place_phone in rec_phones:
            matched.append("phone")
            score += 0.30
        else:
            conflicts.append("phone_diff")
            score -= 0.05

    # Organization / DBA name comparison
    org_target = rec.organization_name or (rec.display_name if rec.is_organization else "")
    if org_target:
        is_name_match, jaccard = _name_tokens_match(place.name, org_target)
        if is_name_match:
            matched.append("org_name")
            score += 0.32 if jaccard >= 0.75 else 0.25

    # Provider affiliation / authorized official check across place name & scraped clinician names
    place_lower = (place.name or "").lower()
    affiliated_pool = " ".join(onsite_providers or []) + " " + " ".join(directory_providers or [])
    affiliated_lower = affiliated_pool.lower()

    if not rec.is_organization and rec.last_name:
        last_lower = rec.last_name.strip().lower()
        first_lower = (rec.first_name or "").strip().lower()
        if len(last_lower) >= 3 and re.search(rf"\b{re.escape(last_lower)}\b", affiliated_lower):
            has_first_match = not first_lower or bool(
                re.search(
                    rf"\b{re.escape(first_lower[:1])}[a-z]*\s+{re.escape(last_lower)}\b",
                    affiliated_lower,
                )
            )
            if has_first_match:
                matched.append("provider_affiliation")
                score += 0.28
        elif len(last_lower) >= 3 and re.search(rf"\b{re.escape(last_lower)}\b", place_lower):
            matched.append("provider_last_name")
            score += 0.16

    if rec.is_organization and rec.authorized_official_name:
        auth_parts = [
            p
            for p in re.findall(r"[a-z]+", rec.authorized_official_name.lower())
            if len(p) >= 2
        ]
        if len(auth_parts) >= 2 and all(
            re.search(rf"\b{re.escape(p)}\b", affiliated_lower)
            for p in (auth_parts[0], auth_parts[-1])
        ):
            matched.append("authorized_official_affiliation")
            score += 0.24

    strong_signals = [
        s
        for s in matched
        if s
        in {
            "address_exact",
            "phone",
            "org_name",
            "domain",
            "provider_affiliation",
            "authorized_official_affiliation",
        }
    ]

    clamped_conf = round(max(0.0, min(1.0, score)), 3)
    fatal_conflict = any(
        c in conflicts for c in ("state_mismatch", "domain_mismatch", "suite_mismatch")
    )

    if fatal_conflict:
        # Escalate only if phone + name both align despite e.g. suite/address discrepancy
        if "phone" in strong_signals and "org_name" in strong_signals and (
            "state_mismatch" not in conflicts
        ):
            return EntityResolutionResult(
                disposition="ambiguous",
                confidence=clamped_conf,
                matched_signals=matched,
                conflicting_signals=conflicts,
                needs_ai_review=True,
                reason="Strong name/phone match conflicts with address/suite details.",
            )
        return EntityResolutionResult(
            disposition="separate",
            confidence=clamped_conf,
            matched_signals=matched,
            conflicting_signals=conflicts,
            needs_ai_review=False,
            reason=f"Blocked merge due to {', '.join(conflicts)}.",
        )

    # Require >= 2 independent strong signals for deterministic merge; never merge on 1 signal alone
    if len(strong_signals) >= 2 and clamped_conf >= 0.56:
        return EntityResolutionResult(
            disposition="merge",
            confidence=clamped_conf,
            matched_signals=matched,
            conflicting_signals=conflicts,
            needs_ai_review=False,
            reason=f"Deterministic multi-signal match ({' + '.join(matched)}).",
        )

    if (len(strong_signals) >= 1 and clamped_conf >= 0.28) or (
        matched and conflicts and clamped_conf >= 0.22
    ):
        return EntityResolutionResult(
            disposition="ambiguous",
            confidence=clamped_conf,
            matched_signals=matched,
            conflicting_signals=conflicts,
            needs_ai_review=True,
            reason=f"Single/partial signal match ({', '.join(matched)}); needs corroboration.",
        )

    return EntityResolutionResult(
        disposition="separate",
        confidence=clamped_conf,
        matched_signals=matched,
        conflicting_signals=conflicts,
        needs_ai_review=False,
        reason="Insufficient independent entity signals.",
    )


def evaluate_lead_pair(a: dict[str, Any], b: dict[str, Any]) -> EntityResolutionResult:
    """Compare two assembled lead dictionaries without merging on loose single similarity."""
    matched: list[str] = []
    conflicts: list[str] = []
    score = 0.0

    npi_a = str(a.get("npi") or "").strip()
    npi_b = str(b.get("npi") or "").strip()
    if npi_a.isdigit() and len(npi_a) == 10 and npi_a == npi_b:
        matched.append("npi")
        score += 0.42

    phone_a = normalize_phone10(a.get("phone") or a.get("primary_phone"))
    phone_b = normalize_phone10(b.get("phone") or b.get("primary_phone"))
    if phone_a and phone_b:
        if phone_a == phone_b:
            matched.append("phone")
            score += 0.28
        else:
            conflicts.append("phone_diff")
            score -= 0.05

    addr_a = parse_address_parts(
        a.get("address"), a.get("city"), a.get("state"), a.get("postal_code")
    )
    addr_b = parse_address_parts(
        b.get("address"), b.get("city"), b.get("state"), b.get("postal_code")
    )
    addr_sig, addr_conf = _compare_addresses(addr_a, addr_b)
    if addr_sig == "address_exact":
        matched.append("address")
        score += 0.30
    elif addr_conf:
        conflicts.append(addr_conf)
        score -= 0.35 if addr_conf == "state_mismatch" else 0.16

    dom_a = extract_owned_domain(a.get("website_url"))
    dom_b = extract_owned_domain(b.get("website_url"))
    if dom_a and dom_b:
        if dom_a == dom_b:
            matched.append("website")
            score += 0.34
        else:
            conflicts.append("domain_mismatch")
            score -= 0.28

    name_ok, name_j = _name_tokens_match(
        a.get("facility_name") or a.get("name"),
        b.get("facility_name") or b.get("name"),
    )
    if name_ok:
        matched.append("name")
        score += 0.28 if name_j >= 0.75 else 0.22

    # Note: Distinct NPI + distinct phone + distinct facility name stays separate unless
    # the caller enables explicit shared-director rollup in dedupe.py.

    clamped_conf = round(max(0.0, min(1.0, score)), 3)
    fatal_conflict = any(
        c in conflicts for c in ("state_mismatch", "domain_mismatch", "suite_mismatch")
    )

    if fatal_conflict:
        if "npi" in matched and ("phone" in matched or "name" in matched) and (
            "state_mismatch" not in conflicts
        ):
            return EntityResolutionResult(
                disposition="ambiguous",
                confidence=clamped_conf,
                matched_signals=matched,
                conflicting_signals=conflicts,
                needs_ai_review=True,
                reason=f"NPI parity conflicts with {', '.join(conflicts)}.",
            )
        return EntityResolutionResult(
            disposition="separate",
            confidence=clamped_conf,
            matched_signals=matched,
            conflicting_signals=conflicts,
            needs_ai_review=False,
            reason=f"Kept separate due to {', '.join(conflicts)}.",
        )

    # Require >= 2 independent matching signals before deduplicating/merging
    if len(matched) >= 2 and clamped_conf >= 0.45:
        return EntityResolutionResult(
            disposition="merge",
            confidence=clamped_conf,
            matched_signals=matched,
            conflicting_signals=conflicts,
            needs_ai_review=False,
            reason=f"Verified duplicate ({' + '.join(matched)}).",
        )

    if len(matched) == 1 and clamped_conf >= 0.22:
        return EntityResolutionResult(
            disposition="ambiguous",
            confidence=clamped_conf,
            matched_signals=matched,
            conflicting_signals=conflicts,
            needs_ai_review=True,
            reason=f"Single signal ({matched[0]}); insufficient to merge automatically.",
        )

    return EntityResolutionResult(
        disposition="separate",
        confidence=clamped_conf,
        matched_signals=matched,
        conflicting_signals=conflicts,
        needs_ai_review=False,
        reason="Distinct healthcare entities.",
    )
