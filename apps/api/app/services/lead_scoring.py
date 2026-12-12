import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.core import Employee, Location, ProviderAffiliation, WebsiteIntelligence
from app.repositories import practices as practice_repo
from app.schemas.research import (
    LeadScoreBreakdown,
    PracticeEnrichmentResponse,
)
from app.services import lead_qualifier as qualifier
from app.services.web_research import intelligence_to_read


class ScoringError(Exception):
    """Base error for lead scoring."""


class PracticeNotFoundError(ScoringError):
    """Practice record not found."""


def calculate_lead_score(session: Session, practice_id: uuid.UUID) -> LeadScoreBreakdown:
    """Calculate multi-dimensional explainable qualification score for a healthcare practice."""
    practice = practice_repo.get_practice(session, practice_id)
    if not practice:
        raise PracticeNotFoundError(f"Practice '{practice_id}' was not found.")

    # 1. Scale Pillar (30 pts max)
    provider_count = (
        session.scalar(
            select(func.count(func.distinct(ProviderAffiliation.provider_id))).where(
                ProviderAffiliation.practice_id == practice.id
            )
        )
        or practice.provider_count
        or 0
    )

    location_count = (
        session.scalar(
            select(func.count()).select_from(Location).where(Location.practice_id == practice.id)
        )
        or practice.location_count
        or 0
    )

    employee_count = (
        session.scalar(
            select(func.count()).select_from(Employee).where(Employee.practice_id == practice.id)
        )
        or practice.employee_count
        or 0
    )

    scale_score = 0.0
    # Providers (up to 12 pts)
    if provider_count >= 10:
        scale_score += 12.0
    elif provider_count >= 5:
        scale_score += 9.0
    elif provider_count >= 2:
        scale_score += 6.0
    elif provider_count >= 1:
        scale_score += 3.0

    # Locations (up to 10 pts)
    if location_count >= 4:
        scale_score += 10.0
    elif location_count >= 2:
        scale_score += 7.0
    elif location_count >= 1:
        scale_score += 4.0

    # Employees (up to 8 pts)
    if employee_count >= 10:
        scale_score += 8.0
    elif employee_count >= 3:
        scale_score += 5.0
    elif employee_count >= 1:
        scale_score += 3.0

    # 2. Technology Pillar (25 pts max)
    intel_stmt = (
        select(WebsiteIntelligence)
        .where(WebsiteIntelligence.practice_id == practice.id)
        .order_by(WebsiteIntelligence.updated_at.desc())
        .limit(1)
    )
    intel = session.scalar(intel_stmt)

    tech_score = 0.0
    signals: list[str] = []
    if intel:
        if intel.ehr_signal:
            tech_score += 10.0
            signals.append(f"EHR: {intel.ehr_signal}")
        if intel.patient_portal_signal:
            tech_score += 8.0
            signals.append(f"Portal: {intel.patient_portal_signal}")
        if intel.scheduling_software_signal:
            tech_score += 7.0
            signals.append(f"Scheduling: {intel.scheduling_software_signal}")

    # 3. Reachability Pillar (25 pts max)
    reachability_score = 0.0
    if practice.normalized_phone or practice.main_phone:
        reachability_score += 8.0
        signals.append("Verified Phone")
    if practice.normalized_domain or practice.website_url:
        reachability_score += 7.0
        signals.append("Active Website")
    if practice.business_email:
        reachability_score += 5.0
        signals.append("Direct Email")

    # Decision maker check
    exec_titles = {"administrator", "director", "manager", "ceo", "coo", "officer", "chief"}
    has_exec = False
    employees = session.scalars(
        select(Employee).where(Employee.practice_id == practice.id)
    ).all()
    for emp in employees:
        lower_t = emp.normalized_title.lower()
        if any(term in lower_t for term in exec_titles):
            has_exec = True
            break
    if has_exec:
        reachability_score += 5.0
        signals.append("Key Decision Maker Identified")

    # 4. Verification Pillar (20 pts max)
    verification_score = 0.0
    verified_affiliations = (
        session.scalar(
            select(func.count()).select_from(ProviderAffiliation).where(
                ProviderAffiliation.practice_id == practice.id,
                ProviderAffiliation.verification_status == "verified",
            )
        )
        or 0
    )
    if verified_affiliations > 0:
        verification_score += 10.0
        signals.append("Verified Provider Affiliations")

    if practice.verification_status == "verified":
        verification_score += 5.0
        signals.append("Verified Practice Entity")

    if practice.specialties:
        verification_score += 5.0
        signals.append("Clinical Specialties Mapped")

    total_score = round(scale_score + tech_score + reachability_score + verification_score, 1)

    # Determine Tier
    if total_score >= 80.0:
        tier = "TIER_1_ENTERPRISE"
        summary = (
            f"High-value target with {provider_count} provider(s), {location_count} location(s), "
            f"and established digital infrastructure ({', '.join(signals[:3])})."
        )
        recommended_angle = (
            "Enterprise platform integration pitch focusing on clinical workflow automation, "
            "multi-location interoperability, and EHR data sync."
        )
    elif total_score >= 60.0:
        tier = "TIER_2_EXPANSION"
        summary = (
            f"Solid expansion account with {provider_count} provider(s) and strong reachability."
        )
        recommended_angle = (
            "Growth enablement and patient engagement pitch highlighting scheduling and portal."
        )
    elif total_score >= 40.0:
        tier = "TIER_3_EMERGING"
        summary = "Emerging practice with partial digital presence; suitable for outreach."
        recommended_angle = "Modernization angle focusing on digital intake and verified contacts."
    else:
        tier = "TIER_4_UNVERIFIED"
        summary = "Early-stage lead requiring NPI registry and website signal enrichment."
        recommended_angle = "Data enrichment sprint required before active sales outreach."

    # Separate data verification reliability from commercial RCM opportunity score
    ownership_type, _ = qualifier.classify_practice_ownership(
        practice.practice_name,
        legal_name=practice.legal_business_name,
        website_url=practice.website_url,
        users_count=max(1, provider_count),
    )
    verif_reliability = round(min(100.0, (verification_score / 20.0) * 65.0 + (
        15.0 if practice.main_phone else 0.0
    ) + (10.0 if practice.website_url else 0.0) + (10.0 if practice.business_email else 0.0)), 1)

    rcm_base = 40.0
    if ownership_type in {"solo_independent", "small_group_independent"}:
        rcm_base += 18.0
    if practice.main_phone:
        rcm_base += 10.0
    if not (intel and intel.billing_platform_signal):
        rcm_base += 12.0
    if not (intel and intel.patient_portal_signal):
        rcm_base += 8.0
    if not (intel and intel.scheduling_software_signal):
        rcm_base += 6.0
    rcm_score = round(max(10.0, min(98.0, rcm_base)), 1)

    primary_spec = (
        practice.specialties[0].specialty.canonical_name
        if practice.specialties and practice.specialties[0].specialty
        else "General"
    )
    service_recs = qualifier.recommend_specialty_services(
        primary_spec,
        ownership_type=ownership_type,
        has_portal=bool(intel and intel.patient_portal_signal),
        booking_cta_found=bool(intel and intel.scheduling_software_signal),
        detected_ehr=[intel.ehr_signal] if (intel and intel.ehr_signal) else [],
        users_count=max(1, provider_count),
    )

    return LeadScoreBreakdown(
        scale_score=scale_score,
        technology_score=tech_score,
        reachability_score=reachability_score,
        verification_score=verification_score,
        total_score=total_score,
        tier=tier,
        summary=summary,
        recommended_angle=recommended_angle,
        signals_detected=signals,
        verification_reliability_score=verif_reliability,
        rcm_opportunity_score=rcm_score,
        ownership_type=ownership_type,
        service_recommendations=service_recs,
    )


def enrich_practice(session: Session, practice_id: uuid.UUID) -> PracticeEnrichmentResponse:
    """Generate comprehensive intelligence and lead scoring dossier for a practice."""
    practice = practice_repo.get_practice(session, practice_id)
    if not practice:
        raise PracticeNotFoundError(f"Practice '{practice_id}' was not found.")

    score = calculate_lead_score(session, practice_id)

    intel_stmt = (
        select(WebsiteIntelligence)
        .where(WebsiteIntelligence.practice_id == practice.id)
        .order_by(WebsiteIntelligence.updated_at.desc())
        .limit(1)
    )
    intel = session.scalar(intel_stmt)
    intel_read = intelligence_to_read(intel) if intel else None

    provider_count = (
        session.scalar(
            select(func.count(func.distinct(ProviderAffiliation.provider_id))).where(
                ProviderAffiliation.practice_id == practice.id
            )
        )
        or practice.provider_count
        or 0
    )

    location_count = (
        session.scalar(
            select(func.count()).select_from(Location).where(Location.practice_id == practice.id)
        )
        or practice.location_count
        or 0
    )

    employee_count = (
        session.scalar(
            select(func.count()).select_from(Employee).where(Employee.practice_id == practice.id)
        )
        or practice.employee_count
        or 0
    )

    return PracticeEnrichmentResponse(
        practice_id=practice.id,
        practice_name=practice.practice_name,
        lead_score=score,
        website_intelligence=intel_read,
        provider_count=provider_count,
        location_count=location_count,
        employee_count=employee_count,
    )
