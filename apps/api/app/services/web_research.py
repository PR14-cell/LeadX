import hashlib
import re
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.core import WebsiteIntelligence
from app.models.research import (
    ResearchEvidence,
    ResearchSource,
    ResearchSubject,
)
from app.repositories import practices as practice_repo
from app.schemas.research import TechnologySignal, WebsiteIntelligenceRead
from app.services.normalization import normalize_domain
from app.services.outbound import SafeOutboundClient

USER_AGENT = "HealthcareLeadIntelligenceBot/1.0 (+https://example.com/bot)"

HEALTHCARE_TECH_SIGNATURES: dict[str, dict[str, list[str]]] = {
    "ehr": {
        "Epic Systems": ["mychart", "epic systems", "epic.com", "epiclink"],
        "Cerner / Oracle Health": ["cerner", "healthelife", "oracle health"],
        "AthenaHealth": ["athenahealth", "athenanet", "athenaone"],
        "eClinicalWorks": ["eclinicalworks", "healow", "ecwcloud"],
        "NextGen Healthcare": ["nextgen", "nextgen.com"],
        "Modernizing Medicine": ["modmed", "ema.md", "modernizing medicine"],
        "Kareo": ["kareo.com", "kareo ehr"],
    },
    "patient_portal": {
        "MyChart": ["mychart", "mychart."],
        "Healow": ["healow.com", "healow"],
        "FollowMyHealth": ["followmyhealth", "fmh"],
        "NexHealth Portal": ["nexhealth.com/portal", "nexhealth"],
        "InteliChart": ["intelichart.com", "patientportal.net"],
    },
    "scheduling": {
        "Zocdoc": ["zocdoc.com", "zocdoc"],
        "NexHealth": ["nexhealth.com/scheduling", "nexhealth widget"],
        "Klara": ["klara.com", "klara widget"],
        "Solv Health": ["solvhealth.com"],
        "Acuity Scheduling": ["acuityscheduling.com"],
        "Phreesia": ["phreesia.net", "phreesia"],
    },
    "billing": {
        "Waystar": ["waystar.com", "waystar"],
        "AdvancedMD": ["advancedmd.com", "advancedmd"],
        "Kareo Billing": ["kareo.com/billing"],
    },
}


class WebResearchError(Exception):
    """Base error for web research operations."""


class PracticeNotFoundError(WebResearchError):
    """Target practice not found."""


def detect_technology_signals(html_content: str) -> list[TechnologySignal]:
    """Scan HTML text against healthcare technology signatures."""
    lower_content = html_content.casefold()
    detected: list[TechnologySignal] = []
    seen: set[str] = set()

    for category, vendors in HEALTHCARE_TECH_SIGNATURES.items():
        for vendor_name, patterns in vendors.items():
            for pat in patterns:
                if pat in lower_content:
                    if vendor_name not in seen:
                        seen.add(vendor_name)
                        # Extract context snippet
                        idx = lower_content.find(pat)
                        snippet_start = max(0, idx - 40)
                        snippet_end = min(len(html_content), idx + len(pat) + 40)
                        raw_snippet = html_content[snippet_start:snippet_end].replace("\n", " ")
                        cleaned_snippet = re.sub(r"\s+", " ", raw_snippet).strip()

                        detected.append(
                            TechnologySignal(
                                category=category,
                                name=vendor_name,
                                confidence=0.90 if pat.endswith(".com") else 0.80,
                                evidence_snippet=cleaned_snippet,
                            )
                        )
                    break
    return detected


def ensure_domain_source(session: Session, domain: str) -> ResearchSource:
    """Ensure a ResearchSource exists for the target practice website domain."""
    clean_domain = domain.casefold()
    stmt = select(ResearchSource).where(ResearchSource.base_domain == clean_domain).limit(1)
    source = session.scalar(stmt)
    if not source:
        source = ResearchSource(
            name=f"Website: {clean_domain}",
            source_type="website",
            base_domain=clean_domain,
            source_category="practice_website",
            access_method="http_scrape",
            requests_per_minute=30,
            max_concurrency=2,
            request_timeout_seconds=10,
            max_response_bytes=2_000_000,
            enabled=True,
            health_status="healthy",
        )
        session.add(source)
        session.flush()
    return source


def intelligence_to_read(intel: WebsiteIntelligence) -> WebsiteIntelligenceRead:
    signals_data = intel.technology_signals or []
    signals: list[TechnologySignal] = []
    for s in signals_data:
        if isinstance(s, dict):
            signals.append(
                TechnologySignal(
                    category=s.get("category", "unknown"),
                    name=s.get("name", "Unknown"),
                    confidence=float(s.get("confidence", 0.8)),
                    evidence_snippet=s.get("evidence_snippet"),
                )
            )

    return WebsiteIntelligenceRead(
        id=intel.id,
        practice_id=intel.practice_id,
        website_url=intel.website_url,
        domain=intel.domain,
        availability_status=intel.availability_status,
        technology_signals=signals,
        patient_portal_signal=intel.patient_portal_signal,
        scheduling_software_signal=intel.scheduling_software_signal,
        ehr_signal=intel.ehr_signal,
        billing_platform_signal=intel.billing_platform_signal,
        last_checked_at=intel.last_checked_at,
        last_verified_at=intel.last_verified_at,
        created_at=intel.created_at,
        updated_at=intel.updated_at,
    )


def research_practice_website(
    session: Session,
    *,
    practice_id: uuid.UUID,
    override_url: str | None = None,
    html_content: str | None = None,
    settings: Settings | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> WebsiteIntelligenceRead:
    """Safely research practice website, detect tech signals, and persist findings."""
    practice = practice_repo.get_practice(session, practice_id)
    if not practice:
        raise PracticeNotFoundError(f"Practice '{practice_id}' was not found.")

    target_url = override_url or practice.website_url
    if not target_url:
        target_url = f"https://{practice.normalized_domain}" if practice.normalized_domain else None
    if not target_url:
        raise WebResearchError("Practice has no configured website URL or domain.")

    domain = normalize_domain(target_url) or urlsplit(target_url).hostname or "unknown.domain"
    source = ensure_domain_source(session, domain)

    # 1. Fetch content safely or use provided content
    raw_html = html_content
    availability = "available"
    now = datetime.now(UTC)

    if raw_html is None:
        try:
            timeout_sec = float(settings.research_request_timeout_seconds) if settings else 10.0
            max_bytes = int(settings.research_max_response_bytes) if settings else 2_000_000
            client = SafeOutboundClient(
                timeout_seconds=timeout_sec,
                max_response_bytes=max_bytes,
            )
            response = client.get(target_url, headers={"User-Agent": USER_AGENT})
            raw_html = response.body.decode("utf-8", errors="replace")
            availability = "available"
        except Exception:
            # Fallback if connection fails or offline
            raw_html = ""
            availability = "unavailable"

    # 2. Extract technology signals
    detected_signals = detect_technology_signals(raw_html) if raw_html else []

    ehr_signal = next((s.name for s in detected_signals if s.category == "ehr"), None)
    portal_signal = next((s.name for s in detected_signals if s.category == "patient_portal"), None)
    sched_signal = next((s.name for s in detected_signals if s.category == "scheduling"), None)
    billing_signal = next((s.name for s in detected_signals if s.category == "billing"), None)

    # 3. Find or create WebsiteIntelligence
    stmt = (
        select(WebsiteIntelligence)
        .where(
            WebsiteIntelligence.practice_id == practice.id,
            WebsiteIntelligence.domain == domain,
        )
        .limit(1)
    )
    intel = session.scalar(stmt)
    signals_json = [s.model_dump() for s in detected_signals]

    if not intel:
        intel = WebsiteIntelligence(
            practice_id=practice.id,
            website_url=target_url,
            domain=domain,
            availability_status=availability,
            technology_signals=signals_json,
            ehr_signal=ehr_signal,
            patient_portal_signal=portal_signal,
            scheduling_software_signal=sched_signal,
            billing_platform_signal=billing_signal,
            source_id=source.id,
            last_checked_at=now,
            last_verified_at=now if availability == "available" else None,
        )
        session.add(intel)
        session.flush()

        # Register website intelligence research subject
        sub = ResearchSubject(
            entity_type="website",
            website_intelligence_id=intel.id,
        )
        session.add(sub)
    else:
        intel.website_url = target_url
        intel.availability_status = availability
        intel.technology_signals = signals_json
        intel.ehr_signal = ehr_signal
        intel.patient_portal_signal = portal_signal
        intel.scheduling_software_signal = sched_signal
        intel.billing_platform_signal = billing_signal
        intel.last_checked_at = now
        if availability == "available":
            intel.last_verified_at = now

    # 4. Record evidence for each detected signal
    # Get subject for the practice
    practice_sub_stmt = (
        select(ResearchSubject)
        .where(ResearchSubject.practice_id == practice.id)
        .limit(1)
    )
    practice_sub = session.scalar(practice_sub_stmt)
    if not practice_sub:
        practice_sub = ResearchSubject(entity_type="practice", practice_id=practice.id)
        session.add(practice_sub)
        session.flush()

    if raw_html:
        content_hash = hashlib.sha256(raw_html.encode("utf-8")).hexdigest()
        for signal in detected_signals:
            evidence = ResearchEvidence(
                subject_id=practice_sub.id,
                field_name=f"technology.{signal.category}",
                observed_value={"name": signal.name, "snippet": signal.evidence_snippet},
                source_id=source.id,
                source_url=target_url,
                collected_at=now,
                confidence_score=signal.confidence,
                evidence_status="verified",
                content_hash=content_hash,
            )
            session.add(evidence)

    practice_repo.add_practice_audit_event(
        session,
        action="website.researched",
        practice_id=practice.id,
        actor_user_id=actor_user_id,
    )
    session.flush()

    return intelligence_to_read(intel)


def get_practice_website_intelligence(
    session: Session, practice_id: uuid.UUID
) -> WebsiteIntelligenceRead | None:
    """Retrieve existing website intelligence for practice."""
    stmt = (
        select(WebsiteIntelligence)
        .where(WebsiteIntelligence.practice_id == practice_id)
        .order_by(WebsiteIntelligence.updated_at.desc())
        .limit(1)
    )
    intel = session.scalar(stmt)
    return intelligence_to_read(intel) if intel else None
