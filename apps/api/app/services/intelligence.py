"""Relational field-level evidence, history, job, duplicate, and anomaly persistence.

Strictly reuses the existing SQLAlchemy research models (`ResearchSource`,
`ResearchSubject`, `ResearchEvidence`, `VerificationHistory`, `ResearchJob`,
`DuplicateCandidate`, `DataQualityIssue`) without creating parallel tables.
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.core import (
    Location,
    Person,
    Practice,
    PracticeSpecialty,
    Provider,
    ProviderAffiliation,
    Specialty,
)
from app.models.research import (
    DataQualityIssue,
    DuplicateCandidate,
    ResearchEvidence,
    ResearchJob,
    ResearchSource,
    ResearchSubject,
    VerificationHistory,
    VerificationQueueItem,
)
from app.services import lead_qualifier as qualifier
from app.services.normalization import normalize_domain, normalize_name, normalize_phone

_SOURCE_META: dict[str, dict[str, Any]] = {
    "CMS NPI Registry": {
        "source_type": "api",
        "base_domain": "npiregistry.cms.hhs.gov",
        "source_category": "government_registry",
        "access_method": "rest_api",
        "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS["CMS NPI Registry"],
    },
    "Google Maps Places API": {
        "source_type": "api",
        "base_domain": "places.googleapis.com",
        "source_category": "maps_directory",
        "access_method": "rest_api",
        "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS["Google Maps Places API"],
    },
    "Onsite Website Scraper": {
        "source_type": "web",
        "base_domain": "clinic-websites.public",
        "source_category": "official_website",
        "access_method": "https_get",
        "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS["Onsite Website Scraper"],
    },
    "RDAP Domain Registry": {
        "source_type": "api",
        "base_domain": "rdap.org",
        "source_category": "domain_registry",
        "access_method": "rest_api",
        "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS["RDAP Domain Registry"],
    },
    "Bing Search": {
        "source_type": "search",
        "base_domain": "www.bing.com",
        "source_category": "search_index",
        "access_method": "https_get",
        "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS["Bing Search"],
    },
    "CMS Care Compare": {
        "source_type": "api",
        "base_domain": "data.cms.gov",
        "source_category": "government_registry",
        "access_method": "rest_api",
        "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS["CMS Care Compare"],
    },
    "UK CQC Directory": {
        "source_type": "api",
        "base_domain": "api.cqc.org.uk",
        "source_category": "government_registry",
        "access_method": "rest_api",
        "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS["UK CQC Directory"],
    },
}


def ensure_research_source(session: Session, name: str) -> ResearchSource:
    """Get or create a ResearchSource row with its canonical reliability weight."""
    existing = session.scalar(select(ResearchSource).where(ResearchSource.name == name))
    meta = _SOURCE_META.get(
        name,
        {
            "source_type": "web",
            "base_domain": "external.public",
            "source_category": "directory",
            "access_method": "https_get",
            "reliability": qualifier.SOURCE_RELIABILITY_WEIGHTS.get(name, 0.6),
        },
    )
    if existing:
        if abs((existing.reliability_weight or 0.0) - float(meta["reliability"])) > 0.001:
            existing.reliability_weight = float(meta["reliability"])
        return existing

    src = ResearchSource(
        name=name,
        source_type=str(meta["source_type"]),
        base_domain=str(meta["base_domain"]),
        source_category=str(meta["source_category"]),
        access_method=str(meta["access_method"]),
        enabled=True,
        health_status="healthy",
        reliability_weight=float(meta["reliability"]),
    )
    session.add(src)
    session.flush()
    return src


def get_or_create_practice_subject(session: Session, practice_id: uuid.UUID) -> ResearchSubject:
    """Return the existing ResearchSubject for a practice or register one."""
    subj = session.scalar(
        select(ResearchSubject).where(ResearchSubject.practice_id == practice_id)
    )
    if subj:
        return subj
    subj = ResearchSubject(entity_type="practice", practice_id=practice_id)
    session.add(subj)
    session.flush()
    return subj


def _find_or_upsert_practice(
    session: Session,
    item: dict[str, Any],
    *,
    now: datetime,
) -> tuple[Practice, ResearchSubject]:
    """Match an existing Practice safely across partial unique constraints or create a new one."""
    facility_name = str(item.get("facility_name") or item.get("name") or "Unknown Clinic")[:300]
    norm_name = normalize_name(facility_name) or "clinic"
    norm_domain = normalize_domain(item.get("website_url"))
    raw_phone = item.get("phone") or item.get("primary_phone")
    norm_phone = normalize_phone(raw_phone)

    practice: Practice | None = None
    if norm_domain:
        practice = session.scalar(select(Practice).where(Practice.normalized_domain == norm_domain))
    if practice is None and norm_phone:
        practice = session.scalar(
            select(Practice).where(
                Practice.normalized_name == norm_name,
                Practice.normalized_phone == norm_phone,
            )
        )
    if practice is None and not norm_domain and not norm_phone:
        practice = session.scalar(
            select(Practice).where(
                Practice.normalized_name == norm_name,
                Practice.normalized_domain.is_(None),
                Practice.normalized_phone.is_(None),
            )
        )

    confirmed_dt: date | None = None
    if item.get("confirmed_opening_date"):
        try:
            confirmed_dt = date.fromisoformat(str(item["confirmed_opening_date"])[:10])
        except ValueError:
            confirmed_dt = None

    if practice is None:
        practice = Practice(
            practice_name=facility_name,
            normalized_name=norm_name,
            legal_business_name=(str(item["legal_name"])[:300] if item.get("legal_name") else None),
            website_url=(str(item["website_url"])[:2048] if item.get("website_url") else None),
            normalized_domain=norm_domain,
            main_phone=(str(raw_phone)[:40] if raw_phone else None),
            normalized_phone=norm_phone,
            business_email=(str(item["email"])[:320] if item.get("email") else None),
            provider_count=int(item.get("users_count") or 1),
            ownership_type=(
                str(item["ownership_type"])[:50] if item.get("ownership_type") else None
            ),
            confirmed_opening_date=confirmed_dt,
            estimated_opening_period=(
                str(item["estimated_opening_period"])[:80]
                if item.get("estimated_opening_period")
                else None
            ),
            rcm_opportunity_score=item.get("rcm_opportunity_score"),
            verification_reliability_score=item.get("verification_score"),
            identity_confidence=item.get("identity_confidence"),
            business_existence_confidence=item.get("business_existence_confidence"),
            contact_accuracy_confidence=item.get("contact_accuracy_confidence"),
            practice_independence_confidence=item.get("practice_independence_confidence"),
            scoring_version=(
                str(item["scoring_version"])[:40] if item.get("scoring_version") else None
            ),
            service_recommendations=list(item.get("service_recommendations") or []),
            status="active",
            verification_status=(
                "verified" if item.get("npi_status") == "verified" else "unverified"
            ),
            first_discovered_at=now,
            last_researched_at=now,
            last_verified_at=now if item.get("npi_status") == "verified" else None,
        )
        session.add(practice)
        session.flush()
    else:
        practice.last_researched_at = now
        if item.get("ownership_type"):
            practice.ownership_type = str(item["ownership_type"])[:50]
        if confirmed_dt:
            practice.confirmed_opening_date = confirmed_dt
        if item.get("estimated_opening_period"):
            practice.estimated_opening_period = str(item["estimated_opening_period"])[:80]
        if item.get("rcm_opportunity_score") is not None:
            practice.rcm_opportunity_score = float(item["rcm_opportunity_score"])
        if item.get("verification_score") is not None:
            practice.verification_reliability_score = float(item["verification_score"])
        if item.get("identity_confidence") is not None:
            practice.identity_confidence = float(item["identity_confidence"])
        if item.get("business_existence_confidence") is not None:
            practice.business_existence_confidence = float(item["business_existence_confidence"])
        if item.get("contact_accuracy_confidence") is not None:
            practice.contact_accuracy_confidence = float(item["contact_accuracy_confidence"])
        if item.get("practice_independence_confidence") is not None:
            practice.practice_independence_confidence = float(
                item["practice_independence_confidence"]
            )
        if item.get("scoring_version"):
            practice.scoring_version = str(item["scoring_version"])[:40]
        if item.get("service_recommendations"):
            practice.service_recommendations = list(item["service_recommendations"])
        session.flush()

    loc = session.scalar(
        select(Location).where(Location.practice_id == practice.id).limit(1)
    )
    if loc is None:
        raw_state = str(item.get("state") or "").strip().upper()
        if len(raw_state) == 2 and raw_state.isalpha():
            city_val = (str(item.get("city") or "Metropolitan Area").strip() or "Unknown")[:120]
            addr1 = (str(item.get("address") or city_val).strip() or city_val)[:300]
            zip_val = (str(item.get("postal_code") or "00000").strip()[:15] or "00000")
            country_val = (str(item.get("country") or "US").strip()[:2].upper() or "US")
            loc = Location(
                practice_id=practice.id,
                facility_name=facility_name[:300],
                normalized_name=(normalize_name(facility_name) or "clinic")[:300],
                address_line_1=addr1,
                normalized_address=(
                    normalize_name(f"{addr1} {city_val} {raw_state} {zip_val}") or "unknown"
                )[:700],
                city=city_val,
                state=raw_state,
                zip_code=zip_val,
                country=country_val,
                phone=(str(raw_phone)[:40] if raw_phone else None),
                normalized_phone=norm_phone,
                phone_type=(str(item["phone_type"])[:40] if item.get("phone_type") else "unknown"),
                phone_verified_at=(now if item.get("phone_type") == "verified_direct" else None),
                status="active",
                first_discovered_at=now,
            )
            session.add(loc)
            session.flush()
    elif item.get("phone_type") or item.get("address"):
        if item.get("phone_type"):
            loc.phone_type = str(item["phone_type"])[:40]
        if item.get("phone_type") == "verified_direct":
            loc.phone_verified_at = now

    raw_spec = str(item.get("specialty") or "").strip()[:160]
    norm_spec = (normalize_name(raw_spec) or "")[:160]
    if raw_spec and norm_spec:
        spec = session.scalar(
            select(Specialty).where(
                or_(Specialty.normalized_name == norm_spec, Specialty.canonical_name == raw_spec)
            )
        )
        if spec is None:
            spec = Specialty(canonical_name=raw_spec, normalized_name=norm_spec, is_active=True)
            session.add(spec)
            session.flush()
        existing_link = session.scalar(
            select(PracticeSpecialty).where(
                PracticeSpecialty.practice_id == practice.id,
                PracticeSpecialty.specialty_id == spec.id,
            )
        )
        if existing_link is None:
            session.add(
                PracticeSpecialty(practice_id=practice.id, specialty_id=spec.id, is_primary=True)
            )
            session.flush()

    npi_val = str(item.get("npi") or "").strip()
    prov_enum = item.get("provider_npi_enumeration_date")
    if npi_val.isdigit() and len(npi_val) == 10 and prov_enum:
        prov = session.scalar(select(Provider).where(Provider.npi == npi_val))
        if prov is not None:
            try:
                prov.npi_enumeration_date = date.fromisoformat(str(prov_enum)[:10])
            except ValueError:
                pass

    subject = get_or_create_practice_subject(session, practice.id)
    return practice, subject


def record_field_evidence_and_history(
    session: Session,
    *,
    subject_id: uuid.UUID,
    field_name: str,
    value: Any,
    source: ResearchSource,
    source_url: str | None = None,
    confidence: float = 0.7,
    status: str = "verified",
    extraction_method: str = "deterministic",
    conflicting_values: list[Any] | None = None,
    verification_method: str = "discovery_pipeline",
    evidence_reason: str | None = None,
    actor_user_id: uuid.UUID | None = None,
    now: datetime,
) -> None:
    """Persist field-level ResearchEvidence and VerificationHistory with conflict preservation."""
    if value is None or value == "":
        return
    serialized = json.dumps(value, sort_keys=True, default=str)
    c_hash = hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    latest = session.scalar(
        select(ResearchEvidence)
        .where(
            ResearchEvidence.subject_id == subject_id,
            ResearchEvidence.field_name == field_name,
        )
        .order_by(ResearchEvidence.collected_at.desc())
        .limit(1)
    )
    earliest = session.scalar(
        select(ResearchEvidence)
        .where(
            ResearchEvidence.subject_id == subject_id,
            ResearchEvidence.field_name == field_name,
        )
        .order_by(ResearchEvidence.collected_at.asc())
        .limit(1)
    )
    first_obs = (earliest.first_observed_at or earliest.collected_at) if earliest else now

    detected_conflicts = list(conflicting_values or [])
    effective_status = status
    history_reason = evidence_reason or "Observed updated field value during LeadX verification."
    if (
        latest is not None
        and latest.content_hash != c_hash
        and latest.evidence_status in {"verified", "strongly_supported"}
        and latest.source_id != source.id
    ):
        detected_conflicts.append(
            {"source_id": str(latest.source_id), "value": latest.observed_value}
        )
        effective_status = "conflicting"
        history_reason = (
            "New observation conflicts with previously verified evidence from another source."
        )

    ev = ResearchEvidence(
        subject_id=subject_id,
        field_name=field_name,
        observed_value=value,
        source_id=source.id,
        source_url=source_url,
        first_observed_at=first_obs,
        collected_at=now,
        verified_at=now if effective_status in {"verified", "strongly_supported"} else None,
        confidence_score=max(0.0, min(1.0, float(confidence))),
        evidence_status=effective_status,
        extraction_method=extraction_method,
        conflicting_values=detected_conflicts or None,
        content_hash=c_hash,
    )
    session.add(ev)

    if latest is None or latest.content_hash != c_hash:
        session.add(
            VerificationHistory(
                subject_id=subject_id,
                field_name=field_name,
                previous_value=latest.observed_value if latest else None,
                new_value=value,
                verification_method=verification_method,
                source_id=source.id,
                changed_at=now,
                status=effective_status,
                reason=history_reason,
                actor_user_id=actor_user_id,
            )
        )


def _upsert_practice_providers(
    session: Session,
    practice: Practice,
    item: dict[str, Any],
    *,
    source: ResearchSource,
    now: datetime,
) -> None:
    """Persist individual NPI-1 clinicians separately as Person/Provider/Affiliation rows."""
    raw_providers = item.get("_affiliated_providers") or item.get("affiliated_providers") or []
    if not raw_providers:
        return

    loc = session.scalar(select(Location).where(Location.practice_id == practice.id).limit(1))
    seen_npis: set[str] = set()
    for p_info in raw_providers:
        if not isinstance(p_info, dict):
            continue
        npi_num = str(p_info.get("npi") or "").strip()
        if not (npi_num.isdigit() and len(npi_num) == 10) or npi_num in seen_npis:
            continue
        seen_npis.add(npi_num)

        provider = session.scalar(select(Provider).where(Provider.npi == npi_num))
        if provider is None:
            display = str(p_info.get("display_name") or "").strip()
            clean_full = re.sub(
                r",?\s*\b(?:MD|DO|DDS|DMD|NP|PA-C|PA|PHARMD)\b\.?$",
                "",
                display,
                flags=re.I,
            ).strip()
            first = str(p_info.get("first_name") or "").strip()
            middle = (str(p_info.get("middle_name") or "").strip() or None)
            last = str(p_info.get("last_name") or "").strip()
            if not (first and last):
                parts = [tok for tok in clean_full.split() if tok]
                first = first or (parts[0] if parts else "Clinician")
                last = last or (parts[-1] if len(parts) > 1 else npi_num)
            full_name = f"{first} {last}".strip()
            person = Person(
                first_name=first[:120],
                middle_name=middle[:120] if middle else None,
                last_name=last[:120],
                full_name=full_name[:300],
                normalized_name=(normalize_name(full_name) or npi_num)[:300],
            )
            session.add(person)
            session.flush()

            enum_dt: date | None = None
            raw_enum = p_info.get("enumeration_date")
            if raw_enum:
                try:
                    cand = date.fromisoformat(str(raw_enum)[:10])
                    if cand <= now.date():
                        enum_dt = cand
                except ValueError:
                    enum_dt = None

            cred = str(p_info.get("credential") or "").strip()[:80] or None
            spec = str(p_info.get("specialty") or item.get("specialty") or "").strip()[:160] or None
            tax_code = str(p_info.get("taxonomy_code") or "").strip()[:20] or None
            gender = str(p_info.get("gender") or "").strip()[:40] or None
            provider = Provider(
                person_id=person.id,
                npi=npi_num,
                credentials=cred,
                taxonomy_code=tax_code,
                primary_specialty=spec,
                npi_enumeration_date=enum_dt,
                gender=gender,
                first_discovered_at=now,
                last_researched_at=now,
                status="active",
            )
            session.add(provider)
            session.flush()

        existing_aff = session.scalar(
            select(ProviderAffiliation).where(
                ProviderAffiliation.provider_id == provider.id,
                ProviderAffiliation.practice_id == practice.id,
            )
        )
        if existing_aff is None:
            session.add(
                ProviderAffiliation(
                    provider_id=provider.id,
                    practice_id=practice.id,
                    location_id=loc.id if loc else None,
                    role="Attending Physician",
                    specialty=(
                        str(p_info.get("specialty") or item.get("specialty") or "")[:160] or None
                    ),
                    is_primary=(len(seen_npis) == 1),
                    verification_status="verified",
                    source_id=source.id,
                    evidence_summary=(
                        "Associated via CMS NPPES co-located NPI-1 and clinic address/roster."
                    ),
                )
            )
            session.flush()

    total_affs = int(
        session.scalar(
            select(func.count())
            .select_from(ProviderAffiliation)
            .where(ProviderAffiliation.practice_id == practice.id)
        )
        or 0
    )
    if total_affs > int(practice.provider_count or 0):
        practice.provider_count = total_affs


def persist_discovery_intelligence(
    session: Session,
    *,
    lead_items: list[dict[str, Any]],
    duplicate_pairs: list[tuple[dict[str, Any], dict[str, Any], list[str]]],
    actor_user_id: uuid.UUID | None,
    query_summary: str,
) -> None:
    """Persist evidence, quality issues, jobs, and duplicate candidates to SQL tables."""
    if not lead_items:
        return
    now = datetime.now(UTC)
    cms_src = ensure_research_source(session, "CMS NPI Registry")
    gmaps_src = ensure_research_source(session, "Google Maps Places API")
    web_src = ensure_research_source(session, "Onsite Website Scraper")
    rdap_src = ensure_research_source(session, "RDAP Domain Registry")

    subject_by_lead_id: dict[str, ResearchSubject] = {}
    req_hash = hashlib.sha256(f"{query_summary}:{now.isoformat()}".encode()).hexdigest()

    for idx, item in enumerate(lead_items):
        if item.get("is_demo_data"):
            continue
        practice, subject = _find_or_upsert_practice(session, item, now=now)
        lead_key = str(item.get("id") or idx)
        subject_by_lead_id[lead_key] = subject

        primary_src = cms_src if item.get("npi_status") == "verified" else (
            gmaps_src if item.get("google_maps_url") else web_src
        )
        _upsert_practice_providers(
            session,
            practice,
            item,
            source=cms_src if item.get("npi_status") == "verified" else primary_src,
            now=now,
        )
        if idx == 0:
            session.add(
                ResearchJob(
                    subject_id=subject.id,
                    source_id=primary_src.id,
                    request_key=req_hash,
                    active_key=None,
                    status="succeeded",
                    requested_by_user_id=actor_user_id,
                    attempt_count=1,
                    started_at=now,
                    finished_at=now,
                )
            )

        field_ev = item.get("field_evidence") or {}
        for f_name, f_meta in field_ev.items():
            if not isinstance(f_meta, dict):
                continue
            src_name = str(f_meta.get("source") or primary_src.name)
            src_obj = (
                cms_src
                if "npi" in src_name.lower() or "cms" in src_name.lower()
                else (
                    rdap_src
                    if "rdap" in src_name.lower()
                    else (gmaps_src if "maps" in src_name.lower() else web_src)
                )
            )
            record_field_evidence_and_history(
                session,
                subject_id=subject.id,
                field_name=f_name,
                value=f_meta.get("value"),
                source=src_obj,
                source_url=f_meta.get("source_url"),
                confidence=float(f_meta.get("confidence") or src_obj.reliability_weight),
                status=str(f_meta.get("status") or "unverified"),
                extraction_method=str(f_meta.get("extraction_method") or "deterministic"),
                conflicting_values=f_meta.get("conflicting_values"),
                actor_user_id=actor_user_id,
                now=now,
            )

        for dq in item.get("data_quality_issues") or []:
            if not isinstance(dq, dict):
                continue
            session.add(
                DataQualityIssue(
                    subject_id=subject.id,
                    field_name=dq.get("field_name"),
                    issue_type=str(dq.get("issue_type") or "validation_warning")[:60],
                    status="open",
                    details=dict(dq.get("details") or {}),
                    detected_at=now,
                )
            )
        enqueue_verification_gaps_for_lead(session, subject_id=subject.id, lead_item=item)

    seen_pairs: set[tuple[uuid.UUID, uuid.UUID]] = set()
    for prim, dup, matched_signals in duplicate_pairs:
        if prim.get("is_demo_data") or dup.get("is_demo_data"):
            continue
        s_a = subject_by_lead_id.get(str(prim.get("id") or ""))
        if s_a is None:
            _, s_a = _find_or_upsert_practice(session, prim, now=now)
        s_b = subject_by_lead_id.get(str(dup.get("id") or ""))
        if s_b is None:
            _, s_b = _find_or_upsert_practice(session, dup, now=now)
        if s_a.id == s_b.id:
            continue
        pair_key = (min(s_a.id, s_b.id), max(s_a.id, s_b.id))
        if pair_key in seen_pairs:
            continue
        seen_pairs.add(pair_key)
        existing_cand = session.scalar(
            select(DuplicateCandidate).where(
                DuplicateCandidate.subject_a_id == pair_key[0],
                DuplicateCandidate.subject_b_id == pair_key[1],
            )
        )
        if existing_cand is None:
            session.add(
                DuplicateCandidate(
                    subject_a_id=pair_key[0],
                    subject_b_id=pair_key[1],
                    match_reasons=[{"signals": matched_signals}],
                    confidence_score=min(1.0, 0.5 + 0.15 * len(matched_signals)),
                    review_status="auto_merged",
                    reviewed_by_user_id=actor_user_id,
                    reviewed_at=now,
                    review_note="Automatically deduplicated via double-validation signals.",
                )
            )

    session.flush()


def enqueue_verification_gaps_for_lead(
    session: Session,
    *,
    subject_id: uuid.UUID,
    lead_item: dict[str, Any],
) -> list[VerificationQueueItem]:
    """Identify the top unresolved fields per lead without scanning every source blindly."""
    created: list[VerificationQueueItem] = []
    existing_fields = set(
        session.scalars(
            select(VerificationQueueItem.field_name).where(
                VerificationQueueItem.subject_id == subject_id,
                VerificationQueueItem.status.in_(("pending", "in_progress")),
            )
        ).all()
    )

    rcm_score = float(lead_item.get("rcm_opportunity_score") or 50.0)
    gaps: list[tuple[str, str, float, float, str]] = []

    if lead_item.get("phone") and lead_item.get("phone_type") == "unknown":
        p_score = round(min(98.0, rcm_score * 0.6 + 38.0), 1)
        gaps.append(
            (
                "phone_type",
                "phone_role_unknown",
                p_score,
                round(p_score / 100.0, 3),
                "Run website contact/IVR check to verify direct vs centralized line",
            )
        )

    has_npi = lead_item.get("npi") not in (None, "", "Unmatched")
    has_provider = bool(lead_item.get("provider_name"))
    website_url = lead_item.get("website_url")
    if has_npi and has_provider and website_url and not lead_item.get("activity_signals"):
        if float(lead_item.get("identity_confidence") or 70.0) < 85.0:
            clean_prov = re.sub(r"\([^)]*\)", "", str(lead_item.get("provider_name"))).strip()
            clean_prov = re.sub(
                r",?\s*\b(?:MD|DO|DDS|DMD|NP|PA|PA-C|PHARMD)\b\.?", "", clean_prov, flags=re.I
            ).strip()
            fac = str(lead_item.get("facility_name") or "").strip()
            loc_str = " ".join(p for p in (lead_item.get("city"), lead_item.get("state")) if p)
            action = (
                f'Search "{clean_prov}" "{fac}" {loc_str}'.strip()
                if clean_prov and fac
                else "Verify clinician-practice affiliation via targeted search"
            )
            p_score = round(min(95.0, rcm_score * 0.55 + 34.0), 1)
            gaps.append(
                (
                    "provider_affiliation",
                    "provider_affiliation_uncertain",
                    p_score,
                    round(p_score / 100.0, 3),
                    action,
                )
            )

    if website_url and lead_item.get("ownership_type") in {"unknown", "pe_backed_mso"}:
        cat = (
            "corporate_ownership_suspected"
            if lead_item.get("ownership_type") == "pe_backed_mso"
            else "ownership_unclear"
        )
        p_score = round(min(92.0, rcm_score * 0.50 + 30.0), 1)
        gaps.append(
            (
                "ownership_type",
                cat,
                p_score,
                round(p_score / 100.0, 3),
                "Inspect About/Leadership page for MSO/health-system clues",
            )
        )

    if int(lead_item.get("address_provider_density") or 1) >= 8:
        p_score = round(min(90.0, rcm_score * 0.45 + 32.0), 1)
        gaps.append(
            (
                "address",
                "shared_address_conflict",
                p_score,
                round(p_score / 100.0, 3),
                "Confirm exact suite number and independent reception phone",
            )
        )

    if int(lead_item.get("discrepancies_count") or 0) > 0:
        p_score = round(min(94.0, rcm_score * 0.5 + 36.0), 1)
        gaps.append(
            (
                "location_specialty",
                "specialty_or_location_conflict",
                p_score,
                round(p_score / 100.0, 3),
                "Resolve cross-source location/specialty conflict via complex AI",
            )
        )

    gaps.sort(key=lambda g: g[2], reverse=True)
    for field_name, category, priority, expected_val, rec_action in gaps[:2]:
        if field_name in existing_fields:
            continue
        item = VerificationQueueItem(
            subject_id=subject_id,
            field_name=field_name,
            issue_category=category,
            priority_score=priority,
            expected_value=float(expected_val),
            recommended_action=rec_action[:120],
            status="pending",
            attempts=0,
        )
        session.add(item)
        created.append(item)
    session.flush()
    return created
