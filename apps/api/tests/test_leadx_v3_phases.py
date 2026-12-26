import asyncio
import importlib
import io
import uuid
from datetime import UTC, datetime, timedelta

import openpyxl
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.core import Practice
from app.models.research import (
    DiscoveryRun,
    LeadFeedbackEvent,
    ResearchEvidence,
    ResearchSource,
    StrategyConfig,
    VerificationHistory,
    VerificationQueueItem,
)
from app.schemas.npi import NPIRecord
from app.schemas.research import AICrossReferenceRequest
from app.services import (
    adaptive_planner,
    ai_reasoning,
    dedupe,
    entity_resolution,
    intelligence,
    lead_qualifier,
    onsite_scraper,
    scoring_calibration,
    search_engines,
)
from app.services.google_maps import GooglePlaceRecord
from tests.conftest import issue_auth_headers


def test_phase1_fax_classification_and_specialty_playbooks() -> None:
    fax_direct = lead_qualifier.classify_phone_intelligence("312-555-0177", is_fax=True)
    assert fax_direct.phone_type == "fax"

    fax_label = lead_qualifier.classify_phone_intelligence("Fax: 312-555-0178")
    assert fax_label.phone_type == "fax"

    fax_onsite = lead_qualifier.classify_phone_intelligence(
        "312-555-0179",
        website_text="Appointments: (312) 555-0100 | Fax: (312) 555-0179",
        users_count=1,
        is_solo_npi=True,
    )
    assert fax_onsite.phone_type == "fax"
    assert lead_qualifier.is_direct_phone_type(fax_onsite.phone_type) is False

    gi_recs = lead_qualifier.recommend_specialty_services(
        "Gastroenterology", ownership_type="solo_independent"
    )
    assert any("endoscopy" in r.lower() or "gi/" in r.lower() for r in gi_recs)

    uro_recs = lead_qualifier.recommend_specialty_services(
        "Urology", ownership_type="small_group_independent"
    )
    assert any("urology" in r.lower() or "biologic" in r.lower() for r in uro_recs)


def test_phase1_onsite_rcm_and_search_activity_signals() -> None:
    html = """
    <html>
      <head><title>Midwest GI & Endoscopy Clinic</title></head>
      <body>
        <h1>Now Open in Evanston - Second Office</h1>
        <p>We welcome Dr. Priya Nair, MD to our clinic.
           Accepting Medicare, BCBS, Aetna, and Cigna.</p>
        <p>Prior authorization may be required for specialty procedures.</p>
        <p>Join our team! Now hiring Medical Billing and Coding Specialist
           and Front Desk Receptionist.</p>
        <p>Phone: <a href="tel:8475550100">(847) 555-0100</a> Fax: (847) 555-0199</p>
        <a href="/careers">Careers</a>
        <a href="/insurance">Accepted Insurance</a>
      </body>
    </html>
    """
    subpages = onsite_scraper.find_subpage_urls("https://midwestgi.org", html, limit=3)
    assert any(u.endswith("/careers") for u in subpages)
    assert any(u.endswith("/insurance") for u in subpages)

    parsed = onsite_scraper.parse_onsite_html("https://midwestgi.org", html)
    assert parsed.fax_numbers == ["(847) 555-0199"]
    assert parsed.billing_coding_hiring is True
    assert parsed.front_desk_hiring is True
    assert parsed.prior_auth_mentions is True
    assert set(parsed.accepted_insurances) >= {
        "Medicare",
        "Blue Cross Blue Shield",
        "Aetna",
        "Cigna",
    }
    assert parsed.new_provider_announcements
    assert parsed.expansion_signals

    bing_html = (
        '<a href="https://www.linkedin.com/company/midwest-gi">'
        "Midwest GI - Now hiring biller & opening new location</a>"
    )
    prof = search_engines.extract_directory_profiles_from_html(
        bing_html, "Midwest GI", engine_label="Bing"
    )
    assert any("hiring" in s.lower() for s in prof.activity_signals)
    assert any("opening" in s.lower() or "expansion" in s.lower() for s in prof.activity_signals)


def test_phase1_field_evidence_preserves_first_observed_and_conflicts(practice_engine) -> None:
    t0 = datetime.now(UTC) - timedelta(days=10)
    t1 = datetime.now(UTC) - timedelta(days=2)

    with Session(practice_engine) as session:
        practice = Practice(
            practice_name="Oakbrook GI",
            normalized_name="oakbrook gi",
            first_discovered_at=t0,
        )
        session.add(practice)
        session.flush()
        subject = intelligence.get_or_create_practice_subject(session, practice.id)
        cms = intelligence.ensure_research_source(session, "CMS NPI Registry")
        gmaps = intelligence.ensure_research_source(session, "Google Maps Places API")

        intelligence.record_field_evidence_and_history(
            session,
            subject_id=subject.id,
            field_name="phone",
            value="312-555-0111",
            source=cms,
            confidence=0.95,
            status="verified",
            extraction_method="nppes_api",
            now=t0,
        )
        intelligence.record_field_evidence_and_history(
            session,
            subject_id=subject.id,
            field_name="phone",
            value="312-555-0222",
            source=gmaps,
            confidence=0.85,
            status="likely",
            extraction_method="places_api",
            now=t1,
        )
        session.commit()

        ev_rows = session.scalars(
            select(ResearchEvidence)
            .where(
                ResearchEvidence.subject_id == subject.id,
                ResearchEvidence.field_name == "phone",
            )
            .order_by(ResearchEvidence.collected_at.asc())
        ).all()
        assert len(ev_rows) == 2
        assert ev_rows[0].evidence_status == "verified"
        assert ev_rows[1].evidence_status == "conflicting"
        assert ev_rows[1].first_observed_at.replace(tzinfo=UTC) == t0.replace(tzinfo=UTC)
        assert ev_rows[1].extraction_method == "places_api"
        assert (
            ev_rows[1].conflicting_values
            and ev_rows[1].conflicting_values[0]["value"] == "312-555-0111"
        )

        hist_rows = session.scalars(
            select(VerificationHistory)
            .where(VerificationHistory.subject_id == subject.id)
            .order_by(VerificationHistory.changed_at.asc())
        ).all()
        assert [h.status for h in hist_rows] == ["verified", "conflicting"]
        assert hist_rows[1].previous_value == "312-555-0111"
        assert hist_rows[1].new_value == "312-555-0222"


def test_phase2_entity_resolution_blocks_single_signal_and_suite_mismatch() -> None:
    place = GooglePlaceRecord(
        place_id="plc_1",
        name="Northshore Digestive Specialists",
        formatted_address="450 N Dearborn St, Suite 100, Chicago, IL 60654",
        city="Chicago",
        state="IL",
        postal_code="60654",
        phone="(312) 555-0188",
        website_url="https://northshoredigestive.com",
    )

    # 1. Shared plaza building, DIFFERENT suite -> must remain separate!
    diff_suite_rec = NPIRecord(
        npi="1234567890",
        entity_type="Organization",
        is_organization=True,
        display_name="Northshore Digestive Specialists",
        organization_name="Northshore Digestive Specialists",
        addresses=[
            {
                "address_1": "450 N Dearborn Street, Suite 200",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60654",
                "telephone_number": "312-555-0999",
            }
        ],
    )
    res_suite = entity_resolution.evaluate_place_npi_match(place, diff_suite_rec)
    assert res_suite.disposition == "separate"
    assert "suite_mismatch" in res_suite.conflicting_signals

    # 2. Single phone overlap ONLY with unrelated org/street -> never merge!
    phone_only_rec = NPIRecord(
        npi="1234567891",
        entity_type="Organization",
        is_organization=True,
        display_name="Lakefront Orthopedics LLC",
        organization_name="Lakefront Orthopedics LLC",
        addresses=[
            {
                "address_1": "900 W Jackson Blvd",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60607",
                "telephone_number": "312-555-0188",
            }
        ],
    )
    res_phone_only = entity_resolution.evaluate_place_npi_match(place, phone_only_rec)
    assert res_phone_only.disposition != "merge"

    # 3. Deterministic multi-signal match (street+suite + phone + org name) -> merge without AI!
    exact_rec = NPIRecord(
        npi="1234567892",
        entity_type="Organization",
        is_organization=True,
        display_name="Northshore Digestive Specialists PC",
        organization_name="Northshore Digestive Specialists PC",
        addresses=[
            {
                "address_1": "450 N Dearborn Street",
                "address_2": "Ste 100",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60654",
                "telephone_number": "312-555-0188",
            }
        ],
    )
    res_exact = entity_resolution.evaluate_place_npi_match(place, exact_rec)
    assert res_exact.disposition == "merge"
    assert res_exact.needs_ai_review is False
    assert set(res_exact.matched_signals) >= {"address_exact", "phone", "org_name"}

    # Dedupe blocks aggregator domain collisions and suite mismatches while merging real dupes
    records = [
        {
            "facility_name": "Clinic Alpha",
            "address": "100 Main St, Suite 10",
            "city": "Chicago",
            "state": "IL",
            "postal_code": "60601",
            "phone": "(312) 555-0100",
            "website_url": "https://www.zocdoc.com/doctor-a",
        },
        {
            "facility_name": "Clinic Beta",
            "address": "100 Main St, Suite 20",
            "city": "Chicago",
            "state": "IL",
            "postal_code": "60601",
            "phone": "(312) 555-0101",
            "website_url": "https://www.zocdoc.com/doctor-b",
        },
        {
            "facility_name": "Clinic Alpha Medical Center",
            "address": "100 Main Street Ste 10",
            "city": "Chicago",
            "state": "IL",
            "postal_code": "60601",
            "phone": "312-555-0100",
            "website_url": "https://clinicalpha.org",
        },
    ]
    kept, removed, _, _, _ = dedupe.deduplicate_records_with_resolution(records)
    assert removed == 1
    assert len(kept) == 2


def test_phase2_five_axis_identity_gate_and_evidence_reasons() -> None:
    recency_new = lead_qualifier.RecencyAssessment(
        is_newly_opened=True,
        enum_year=2025,
        recency_note="Confirmed opening 2025",
        recency_confidence="confirmed",
    )

    # Weak identity + strong commercial upside must stay gated <= 48.0!
    unverified_high_rcm = lead_qualifier.compute_five_axis_scores(
        priority_mode="new_direct",
        users_count=3,
        phone_type="verified_direct",
        phone_confidence=0.90,
        ownership_type="small_group_independent",
        recency=recency_new,
        has_npi=False,
        npi_is_organization=False,
        has_phone=True,
        has_email=False,
        email_mx_valid=None,
        has_website=False,
        site_reachable=False,
        booking_cta_found=False,
        has_portal=False,
        has_ehr=False,
        reviews_count=0,
        google_maps_matched=False,
        website_footprint="none",
        address_provider_density=1,
        verified_externals=0,
        sources_reliability=0.30,
        rcm_signals={"billing_coding_hiring": True, "prior_auth_mentions": True},
    )
    assert unverified_high_rcm.identity_confidence < 50.0
    assert unverified_high_rcm.rcm_opportunity_score >= 70.0
    assert unverified_high_rcm.overall_priority <= 48.0
    assert any(
        "identity gate" in r.lower()
        for r in unverified_high_rcm.score_explanations["overall_priority"]
    )

    verified_target = lead_qualifier.compute_five_axis_scores(
        priority_mode="new_direct",
        users_count=4,
        phone_type="verified_direct",
        phone_confidence=0.92,
        ownership_type="small_group_independent",
        recency=recency_new,
        has_npi=True,
        npi_is_organization=True,
        has_phone=True,
        has_email=True,
        email_mx_valid=True,
        has_website=True,
        site_reachable=True,
        booking_cta_found=True,
        has_portal=False,
        has_ehr=False,
        reviews_count=6,
        google_maps_matched=True,
        website_footprint="full_site",
        address_provider_density=1,
        verified_externals=2,
        sources_reliability=0.92,
        business_status="OPERATIONAL",
        entity_resolution_confidence=0.88,
        specialty="Gastroenterology",
        rcm_signals={"billing_coding_hiring": True, "prior_auth_mentions": True},
    )
    assert verified_target.identity_confidence >= 85.0
    assert verified_target.contact_accuracy_confidence >= 80.0
    assert verified_target.practice_independence_confidence >= 80.0
    assert verified_target.overall_priority > unverified_high_rcm.overall_priority + 20.0


def test_phase2_scoring_weight_calibration_and_rollback(practice_engine) -> None:
    with Session(practice_engine) as session:
        practice = Practice(
            practice_name="Calib Clinic",
            normalized_name="calib clinic",
            rcm_opportunity_score=84.0,
            first_discovered_at=datetime.now(UTC),
        )
        session.add(practice)
        session.flush()
        subject = intelligence.get_or_create_practice_subject(session, practice.id)
        p2 = Practice(
            practice_name="Calib Peer Clinic",
            normalized_name="calib peer clinic",
            rcm_opportunity_score=78.0,
            first_discovered_at=datetime.now(UTC),
        )
        session.add(p2)
        session.flush()
        subject2 = intelligence.get_or_create_practice_subject(session, p2.id)
        base = scoring_calibration.ensure_active_scoring_version(session)
        assert base.version_tag == "v3.0-baseline"

        for target_subject_id, ft in (
            (subject.id, "wrong_practice"),
            (subject.id, "disconnected_phone"),
            (subject.id, "corporate_owned_practice"),
            (subject.id, "interested"),
            (subject2.id, "converted_customer"),
        ):
            session.add(
                LeadFeedbackEvent(
                    subject_id=target_subject_id,
                    feedback_type=ft,
                    strategy_version_tag="s_v1",
                    scoring_version=base.version_tag,
                )
            )
        session.flush()

        calibrated = scoring_calibration.calibrate_scoring_weights(
            session, min_feedback_samples=5
        )
        assert calibrated.version_tag == "v3.1-calibrated"
        assert calibrated.is_active is True
        assert calibrated.evaluation_metrics["interested_count"] == 1
        assert calibrated.evaluation_metrics["converted_count"] == 1

        rolled = scoring_calibration.rollback_scoring_version(session, "v3.0-baseline")
        assert rolled is not None and rolled.is_active is True
        session.commit()


def test_phase3_bandit_skips_redundant_and_builds_followup_query() -> None:
    # 1. Website already confirms identity, phone, address, provider -> skip Bing/DuckDuckGo!
    decision_skip = adaptive_planner.select_next_sources(
        candidate_sources=["Bing Search", "DuckDuckGo Search"],
        missing_fields={"reviews"},
        known_fields={"official_website", "phone", "address", "provider_affiliation"},
        identity_confidence=90.0,
        contact_confidence=86.0,
    )
    assert decision_skip.selected_sources == []
    assert set(decision_skip.skipped_redundant) == {"Bing Search", "DuckDuckGo Search"}
    assert decision_skip.stop_reason and "early stop" in decision_skip.stop_reason.lower()

    # 2. Website missing provider affiliation -> trigger targeted clinician + practice search!
    decision_followup = adaptive_planner.select_next_sources(
        candidate_sources=["Bing Search", "DuckDuckGo Search"],
        missing_fields={"provider_affiliation", "activity_signals"},
        known_fields={"official_website", "phone", "address"},
        identity_confidence=72.0,
        contact_confidence=74.0,
        provider_name="Dr. Elena Martinez, MD",
        facility_name="Lakeview Cardiology",
        city="Chicago",
        state="IL",
    )
    assert "Bing Search" in decision_followup.selected_sources
    assert decision_followup.targeted_queries
    assert '"Elena Martinez" "Lakeview Cardiology" Chicago IL' == (
        decision_followup.targeted_queries[0]
    )


def test_phase3_bandit_downweights_unreliable_source_and_adapts_strategy(
    practice_engine,
) -> None:
    with Session(practice_engine) as session:
        base = adaptive_planner.ensure_active_strategy(session)
        assert base.version_tag == adaptive_planner.BASELINE_STRATEGY_TAG

        # Record repeated failures on DuckDuckGo Search until posterior collapses
        for _ in range(12):
            adaptive_planner.record_source_observation(
                session,
                source_name="DuckDuckGo Search",
                verified_useful=False,
                latency_ms=4000,
                cost_usd=0.01,
            )
        stats = adaptive_planner.load_source_stats(session)
        plan = adaptive_planner.select_next_sources(
            candidate_sources=["Bing Search", "DuckDuckGo Search"],
            missing_fields={"directories"},
            known_fields=set(),
            identity_confidence=60.0,
            contact_confidence=55.0,
            source_stats=stats,
        )
        assert "DuckDuckGo Search" in plan.skipped_redundant
        assert "Bing Search" in plan.selected_sources

        # Add feedback & run telemetry -> adapt & test rollback
        practice = Practice(
            practice_name="Adaptive Clinic",
            normalized_name="adaptive clinic",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(practice)
        session.flush()
        subject = intelligence.get_or_create_practice_subject(session, practice.id)
        for ft in ("wrong_practice", "correct_practice", "wrong_practice", "correct_phone"):
            session.add(
                LeadFeedbackEvent(
                    subject_id=subject.id,
                    feedback_type=ft,
                    strategy_version_tag=base.version_tag,
                )
            )
        session.add(
            DiscoveryRun(
                query_summary="Cardiology in IL",
                status="succeeded",
                strategy_version_tag=base.version_tag,
                prompt_tokens=400,
                completion_tokens=120,
            )
        )
        session.flush()

        adapted = adaptive_planner.evaluate_and_adapt_strategy(session, min_feedback_samples=4)
        assert adapted.version_tag == "strat-v3.1-adaptive"
        assert adapted.parent_version_tag == base.version_tag
        assert adapted.decision_thresholds["early_stop_identity"] >= 88.0

        restored = adaptive_planner.rollback_strategy(session, base.version_tag)
        assert restored is not None and restored.is_active is True
        src_row = session.scalar(
            select(ResearchSource).where(ResearchSource.name == "DuckDuckGo Search")
        )
        assert src_row is not None and src_row.health_status in {"degraded", "paused"}
        strat_rows = session.scalars(select(StrategyConfig)).all()
        assert len(strat_rows) >= 2
        session.commit()


def test_phase3_tiered_ai_routing_and_token_tracking(monkeypatch) -> None:
    # Deterministic high-confidence agreement -> skip LLM cleanly (0 tokens)
    tier_skip, _ = adaptive_planner.classify_ai_task_complexity(
        identity_confidence=92.0,
        contact_confidence=85.0,
        discrepancies_count=0,
        entity_resolution_confidence=0.88,
        business_status="OPERATIONAL",
        chain_matched=None,
        has_website_text=True,
        has_npi=True,
    )
    assert tier_skip == "skip"

    # Multi-source conflict -> complex escalation tier
    tier_complex, _ = adaptive_planner.classify_ai_task_complexity(
        identity_confidence=68.0,
        contact_confidence=60.0,
        discrepancies_count=2,
        entity_resolution_confidence=0.52,
        business_status="OPERATIONAL",
        chain_matched=None,
        has_website_text=True,
        has_npi=True,
    )
    assert tier_complex == "complex"

    called_models: list[str] = []

    class _FakeResponse:
        status_code = 200

        def json(self) -> dict:
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"verification_confidence": 82.0, '
                                        '"match_status": "PARTIAL_DISCREPANCY", '
                                        '"ai_reasoning": "Suite verified", '
                                        '"discrepancies": [], "detected_ehr_tech": [], '
                                        '"detected_patient_portal": null, '
                                        '"b2b_sales_angle": "Independent billing outreach"}'
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 310, "candidatesTokenCount": 95},
            }

    def _fake_guarded(client, method, url, **kwargs):  # type: ignore[no-untyped-def]
        called_models.append(url)
        return _FakeResponse()

    monkeypatch.setattr(ai_reasoning.outbound_guard, "guarded_sync_request", _fake_guarded)
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite:///:memory:",
        REDIS_URL="redis://:pass@localhost:6379/0",
        GEMINI_API_KEY="AIzaFakeTestKeyForRoutingChecks00000",
    )

    routine_req = AICrossReferenceRequest(
        practice_name="Routine Clinic",
        website_text_sample="A" * 1200,
        task_complexity="routine",
    )
    routine_res = ai_reasoning.execute_ai_cross_reference(routine_req, settings)
    assert "gemini-2.5-flash" in called_models[-1]
    assert routine_res.prompt_tokens == 310
    assert routine_res.completion_tokens == 95
    assert routine_res.estimated_cost_usd > 0.0

    complex_req = AICrossReferenceRequest(
        practice_name="Conflicted Clinic",
        website_text_sample="Conflicting suites across directories",
        task_complexity="complex",
    )
    complex_res = ai_reasoning.execute_ai_cross_reference(complex_req, settings)
    assert "gemini-2.5-pro" in called_models[-1]
    assert complex_res.estimated_cost_usd > routine_res.estimated_cost_usd


def test_phase4_verification_queue_enqueue_and_resolve(
    practice_client: TestClient, practice_engine, settings: Settings
) -> None:
    admin_hdrs = issue_auth_headers(practice_engine, settings, role="admin")
    with Session(practice_engine) as session:
        intelligence.persist_discovery_intelligence(
            session,
            lead_items=[
                {
                    "id": "lead_q1",
                    "facility_name": "Harborview GI Associates",
                    "provider_name": "Dr. Maya Lin",
                    "specialty": "Gastroenterology",
                    "address": "220 E Huron St",
                    "city": "Chicago",
                    "state": "IL",
                    "npi": "1333333333",
                    "npi_status": "verified",
                    "phone": "312-555-0155",
                    "phone_type": "unknown",
                    "ownership_type": "pe_backed_mso",
                    "address_provider_density": 11,
                    "website_url": None,
                    "identity_confidence": 72.0,
                    "rcm_opportunity_score": 82.0,
                    "sources_scraped": ["CMS NPI Registry"],
                }
            ],
            duplicate_pairs=[],
            actor_user_id=None,
            query_summary="Gastroenterology in IL",
        )
        session.commit()

    q_resp = practice_client.get("/api/v1/research/verification-queue", headers=admin_hdrs)
    assert q_resp.status_code == 200
    items = q_resp.json()
    assert len(items) >= 2
    # Highest expected-value gap should appear first and stay bounded per lead
    assert items[0]["field_name"] in {"phone_type", "address"}
    assert items[0]["status"] == "pending"

    # Attempt resolution with no reachable site -> must transition cleanly to unresolved
    res_resp = practice_client.post(
        f"/api/v1/research/verification-queue/{items[0]['id']}/resolve",
        json={},
        headers=admin_hdrs,
    )
    assert res_resp.status_code == 200
    resolved = res_resp.json()
    assert resolved["status"] == "unresolved"
    assert resolved["attempts"] == 1
    assert "could not be confirmed" in (resolved["resolution_note"] or "").lower()


def test_phase4_feedback_loop_updates_evidence_telemetry_and_separates_conversion(
    practice_client: TestClient, practice_engine, settings: Settings
) -> None:
    admin_hdrs = issue_auth_headers(practice_engine, settings, role="admin")

    # Submit distinct feedback labels by practice_name hint
    r1 = practice_client.post(
        "/api/v1/research/feedback",
        json={
            "practice_name": "Midwest Spine Group",
            "npi": "1444444444",
            "phone": "312-555-0180",
            "feedback_type": "direct_office_line_confirmed",
            "notes": "Spoke directly with clinic coordinator",
            "source_name": "Onsite Website Scraper",
        },
        headers=admin_hdrs,
    )
    assert r1.status_code == 201

    r2 = practice_client.post(
        "/api/v1/research/feedback",
        json={
            "practice_name": "Midwest Spine Group",
            "feedback_type": "interested",
            "notes": "Requested billing proposal",
        },
        headers=admin_hdrs,
    )
    assert r2.status_code == 201

    r3 = practice_client.post(
        "/api/v1/research/feedback",
        json={
            "practice_name": "Stale Number Clinic",
            "feedback_type": "disconnected_phone",
            "source_name": "Bing Search",
        },
        headers=admin_hdrs,
    )
    assert r3.status_code == 201

    r4 = practice_client.post(
        "/api/v1/research/feedback",
        json={
            "practice_name": "Chain MSO Medical",
            "feedback_type": "corporate_owned_practice",
        },
        headers=admin_hdrs,
    )
    assert r4.status_code == 201

    r5 = practice_client.post(
        "/api/v1/research/feedback",
        json={
            "practice_name": "Midwest Spine Group",
            "feedback_type": "converted_customer",
        },
        headers=admin_hdrs,
    )
    assert r5.status_code == 201

    r6 = practice_client.post(
        "/api/v1/research/feedback",
        json={
            "practice_name": "Verified Heart Clinic",
            "feedback_type": "correct_practice",
        },
        headers=admin_hdrs,
    )
    assert r6.status_code == 201

    # Verify timeline inspection reflects direct confirmation and feedback log
    tl_resp = practice_client.get(
        "/api/v1/research/evidence/by-lead",
        params={"practice_name": "Midwest Spine Group"},
        headers=admin_hdrs,
    )
    assert tl_resp.status_code == 200
    tl = tl_resp.json()
    assert any(
        e["field_name"] == "phone_type" and e["observed_value"] == "verified_direct"
        for e in tl["field_evidence"]
    )
    assert len(tl["feedback_events"]) == 3

    # Telemetry must keep interested (1) strictly separate from converted_customer (1)
    tel_resp = practice_client.get("/api/v1/research/telemetry", headers=admin_hdrs)
    assert tel_resp.status_code == 200
    tel = tel_resp.json()
    assert tel["conversion_feedback"]["interested"] == 1
    assert tel["conversion_feedback"]["converted_customer"] == 1
    assert tel["leads_awaiting_verification"] >= 1  # disconnected_phone auto-enqueued

    # After 5 events, auto-calibration and auto-adaptation should have registered new versions
    strat_resp = practice_client.get("/api/v1/research/strategies", headers=admin_hdrs)
    assert strat_resp.status_code == 200
    assert len(strat_resp.json()) >= 2

    # After r5 (total=5) interested was superseded by converted_customer on the same subject
    # (4 distinct subject-domain samples); r6 brings distinct samples to 5 so calibration runs.
    cal_resp = practice_client.post(
        "/api/v1/research/scoring-versions/calibrate", headers=admin_hdrs
    )
    assert cal_resp.status_code == 200
    assert cal_resp.json()["version_tag"] != "v3.0-baseline"

    score_resp = practice_client.get("/api/v1/research/scoring-versions", headers=admin_hdrs)
    assert score_resp.status_code == 200
    assert len(score_resp.json()) >= 2

    # Disconnected phone created an outdated_contact queue item in DB
    with Session(practice_engine) as session:
        q_outdated = session.scalar(
            select(VerificationQueueItem).where(
                VerificationQueueItem.issue_category == "outdated_contact"
            )
        )
        assert q_outdated is not None and q_outdated.status == "pending"


def test_phase4_background_run_lifecycle_and_rbac_enforcement(
    practice_client: TestClient, practice_engine, settings: Settings
) -> None:
    # Enforce auth on all V3 operational endpoints
    assert practice_client.get("/api/v1/research/telemetry").status_code == 401
    assert practice_client.get("/api/v1/research/verification-queue").status_code == 401
    assert (
        practice_client.post(
            "/api/v1/research/feedback",
            json={"practice_name": "Test", "feedback_type": "interested"},
        ).status_code
        == 401
    )
    assert (
        practice_client.post(
            "/api/v1/research/runs",
            json={"category": "Cardiology", "state": "IL"},
        ).status_code
        == 401
    )

    viewer_hdrs = issue_auth_headers(practice_engine, settings, role="viewer")
    admin_hdrs = issue_auth_headers(practice_engine, settings, role="admin")

    # Viewer can read telemetry, but MUST get 403 on write/admin endpoints
    assert (
        practice_client.get("/api/v1/research/telemetry", headers=viewer_hdrs).status_code == 200
    )
    assert (
        practice_client.post(
            "/api/v1/research/feedback",
            json={"practice_name": "Test", "feedback_type": "interested"},
            headers=viewer_hdrs,
        ).status_code
        == 403
    )
    assert (
        practice_client.post(
            "/api/v1/research/strategies/rollback",
            json={"version_tag": "strat-v3.0-baseline"},
            headers=viewer_hdrs,
        ).status_code
        == 403
    )

    # Background run create -> pause -> cancel -> retry lifecycle against isolated SQLite factory
    practice_client.app.state.session_factory = sessionmaker(
        bind=practice_engine, autoflush=False, expire_on_commit=False
    )
    run_resp = practice_client.post(
        "/api/v1/research/runs",
        json={"category": "Cardiology", "state": "IL", "allow_demo_fallback": True},
        headers=admin_hdrs,
    )
    assert run_resp.status_code == 201
    run_id = run_resp.json()["id"]

    pause_resp = practice_client.post(
        f"/api/v1/research/runs/{run_id}/pause", headers=admin_hdrs
    )
    assert pause_resp.status_code == 200
    assert pause_resp.json()["status"] == "paused"

    cancel_resp = practice_client.post(
        f"/api/v1/research/runs/{run_id}/cancel", headers=admin_hdrs
    )
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    list_resp = practice_client.get("/api/v1/research/runs", headers=admin_hdrs)
    assert list_resp.status_code == 200
    assert any(r["id"] == run_id for r in list_resp.json())


def test_debug_discover_stream_persists_intelligence_geography_and_specialty(
    practice_client: TestClient, practice_engine, settings: Settings, monkeypatch
) -> None:
    admin_hdrs = issue_auth_headers(practice_engine, settings, role="admin")

    async def _fake_cms_query(*_args, **_kwargs):  # type: ignore[no-untyped-def]
        return {
            "results": [
                {
                    "number": "1555555555",
                    "enumeration_type": "NPI-2",
                    "basic": {
                        "organization_name": "North Loop Gastroenterology Associates",
                        "enumeration_date": "2024-08-15",
                        "authorized_official_first_name": "Rita",
                        "authorized_official_last_name": "Patel",
                    },
                    "taxonomies": [
                        {"code": "207RG0100X", "desc": "Gastroenterology", "primary": True}
                    ],
                    "addresses": [
                        {
                            "address_purpose": "LOCATION",
                            "address_1": "210 W Superior St Suite 300",
                            "city": "Chicago",
                            "state": "IL",
                            "postal_code": "60654",
                            "telephone_number": "312-555-0190",
                        }
                    ],
                }
            ]
        }

    from app.services import npi as npi_service

    monkeypatch.setattr(npi_service, "query_cms_registry", _fake_cms_query)

    stream_resp = practice_client.post(
        "/api/v1/research/discover/stream",
        json={"category": "Gastroenterology", "state": "IL", "limit": 5},
        headers=admin_hdrs,
    )
    assert stream_resp.status_code == 200
    assert '"stage": "complete"' in stream_resp.text

    # Streamed discovery MUST have committed Location, Specialty, and Evidence into DB!
    tel_resp = practice_client.get("/api/v1/research/telemetry", headers=admin_hdrs)
    assert tel_resp.status_code == 200
    tel = tel_resp.json()
    assert tel["total_discovered_practices"] >= 1
    assert any(g["state"] == "IL" for g in tel["lead_quality_by_geography"])
    assert any(s["specialty"] == "Gastroenterology" for s in tel["lead_quality_by_specialty"])


def test_debug_run_terminal_state_guards_and_csv_five_axis_parity(
    practice_client: TestClient, practice_engine, settings: Settings, monkeypatch
) -> None:
    admin_hdrs = issue_auth_headers(practice_engine, settings, role="admin")
    with Session(practice_engine) as session:
        done_run = DiscoveryRun(
            query_summary="Completed query",
            status="succeeded",
            strategy_version_tag="strat-v3.0-baseline",
        )
        session.add(done_run)
        session.commit()
        done_id = str(done_run.id)

    # Cannot pause or cancel an already-succeeded run
    assert (
        practice_client.post(
            f"/api/v1/research/runs/{done_id}/pause", headers=admin_hdrs
        ).status_code
        == 409
    )
    assert (
        practice_client.post(
            f"/api/v1/research/runs/{done_id}/cancel", headers=admin_hdrs
        ).status_code
        == 409
    )

    async def _fake_onsite(url: str, **_kwargs):  # type: ignore[no-untyped-def]
        return onsite_scraper.OnsiteIntelligence(
            reachable=True,
            site_status="live",
            website_url=url,
            email="billing@solohealth.org",
            email_mx_valid=True,
            phones=["(312) 555-0144"],
            fax_numbers=["(312) 555-0199"],
            billing_coding_hiring=True,
            text_sample="Now hiring medical billing specialist",
        )

    monkeypatch.setattr(onsite_scraper, "scrape_onsite_website", _fake_onsite)
    csv_resp = practice_client.post(
        "/api/v1/research/enrich-csv",
        json={
            "rows": [
                {
                    "name": "Solo GI Office",
                    "city": "Chicago",
                    "state": "IL",
                    "phone": "(312) 555-0199",
                    "website_url": "https://solohealth.org",
                    "specialty": "Gastroenterology",
                }
            ],
            "scrape_websites": True,
            "ai_cross_reference": False,
        },
        headers=admin_hdrs,
    )
    assert csv_resp.status_code == 200
    items = csv_resp.json()["items"]
    assert len(items) == 1
    lead = items[0]
    assert lead["phone_type"] == "fax"
    assert lead["identity_confidence"] is not None
    assert lead["contact_accuracy_confidence"] is not None
    assert lead["scoring_version"] == "v3.0-baseline"
    assert lead["rcm_signals"]["billing_coding_hiring"] is True
    assert lead["score_explanations"]["rcm_opportunity"]


def test_deep_debug_security_concurrency_and_parsing_regressions(
    practice_client: TestClient, practice_engine, settings: Settings, monkeypatch, tmp_path
) -> None:
    admin_hdrs = issue_auth_headers(practice_engine, settings, role="admin")

    # 1. Sheet 3 (Facilities) in generate_leads_excel neutralizes formula injection
    p_resp = practice_client.post(
        "/api/v1/entities/practices",
        json={
            "practice_name": "@EvilPractice",
            "main_phone": "312-555-0101",
            "specialty_ids": [],
        },
        headers=admin_hdrs,
    )
    assert p_resp.status_code == 201
    prac_id = p_resp.json()["id"]
    loc_resp = practice_client.post(
        "/api/v1/entities/locations",
        json={
            "practice_id": prac_id,
            "facility_name": "=CMD|'/C calc'!A0",
            "address_line_1": "+SUM(1+1)",
            "city": "Chicago",
            "state": "IL",
            "zip_code": "60611",
        },
        headers=admin_hdrs,
    )
    assert loc_resp.status_code == 201
    xlsx_resp = practice_client.get("/api/v1/exports/leads/excel", headers=admin_hdrs)
    assert xlsx_resp.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_resp.content))
    ws_fac = wb["Facilities"]
    fac_vals = [c.value for c in ws_fac[ws_fac.max_row]]
    assert fac_vals[0] == "'@EvilPractice"
    assert fac_vals[1] == "'=CMD|'/C calc'!A0"
    assert fac_vals[2] == "'+SUM(1+1)"

    # Discovered leads workbook includes V3 intelligence columns
    from app.services.exports import generate_discovered_leads_excel

    disc_buf = generate_discovered_leads_excel(
        [
            {
                "facility_name": "Solo Heart Clinic",
                "verification_score": 89.5,
                "rcm_opportunity_score": 84.0,
                "ownership_type": "solo_independent",
                "service_recommendations": ["Prior-auth automation"],
            }
        ]
    )
    wb_disc = openpyxl.load_workbook(io.BytesIO(disc_buf.getvalue()))
    ws_disc = wb_disc.active
    disc_headers = [c.value for c in ws_disc[1]]
    assert "Verification Score" in disc_headers
    assert "RCM Opportunity Score" in disc_headers
    assert "Ownership Type" in disc_headers
    assert "Service Recommendations" in disc_headers

    # 2. browser_inspector does not deadlock on HTTP fallback when web_max_concurrency=1
    from app.services import browser_inspector, outbound_guard

    outbound_guard.reset_all_guards()
    outbound_guard.set_runtime_policy(outbound_guard.HostGuardPolicy(web_max_concurrency=1))
    monkeypatch.setattr(
        browser_inspector,
        "validate_https_destination",
        lambda url: ("clinic-test.org", 443, "93.184.216.34"),
    )

    real_import = importlib.import_module

    def _no_playwright(name: str, package=None):
        if name.startswith("playwright"):
            raise ModuleNotFoundError(name)
        return real_import(name, package)

    monkeypatch.setattr(importlib, "import_module", _no_playwright)

    async def _fake_onsite(url: str, **_kwargs):  # type: ignore[no-untyped-def]
        # Verify acquiring host slot under web_max_concurrency=1 succeeds cleanly
        host = await outbound_guard.acquire_host_async(url)
        outbound_guard.release_host_slot(host)
        return onsite_scraper.OnsiteIntelligence(
            website_url=url,
            reachable=True,
            site_status="ok",
            email="care@clinic-test.org",
            estimated_providers_onsite=2,
        )

    monkeypatch.setattr(onsite_scraper, "scrape_onsite_website", _fake_onsite)
    browser_settings = Settings(
        _env_file=None,
        standalone_mode=True,
        discovery_cache_path=str(tmp_path / "cache.sqlite"),
        enable_browser_enrichment=True,
    )
    first_inspect = asyncio.run(
        asyncio.wait_for(
            browser_inspector.inspect_site_with_browser(
                "https://clinic-test.org", settings=browser_settings
            ),
            timeout=2.0,
        )
    )
    second_inspect = asyncio.run(
        asyncio.wait_for(
            browser_inspector.inspect_site_with_browser(
                "https://clinic-test.org", settings=browser_settings
            ),
            timeout=2.0,
        )
    )
    assert first_inspect["mode"] == "http_fallback"
    assert second_inspect["email"] == "care@clinic-test.org"
    outbound_guard.reset_all_guards()

    # 3. adaptive_planner.is_cache_entry_fresh uses ResearchCacheEntry.last_collected_at cleanly
    from app.models.research import ResearchCacheEntry

    with Session(practice_engine) as session:
        subj = intelligence.get_or_create_practice_subject(session, uuid.UUID(prac_id))
        src = intelligence.ensure_research_source(session, "CMS NPI Registry")
        now = datetime.now(UTC)
        session.add(
            ResearchCacheEntry(
                subject_id=subj.id,
                source_id=src.id,
                cache_kind="profile",
                source_cache_key="default",
                content_hash="abc123",
                payload={"name": "Solo"},
                first_collected_at=now,
                last_collected_at=now,
                expires_at=now + timedelta(days=5),
            )
        )
        session.flush()
        assert adaptive_planner.is_cache_entry_fresh(
            session, subject_id=subj.id, source_id=src.id
        ) is True

    # 4. Outbound port :0 validation, Retry-After naive date, & bad Content-Length handling
    from app.services import outbound

    with pytest.raises(outbound.OutboundPolicyError):
        outbound.validate_https_destination("https://example.org:0/path")
    assert outbound_guard.parse_retry_after("Wed, 21 Oct 2015 07:28:00 GMT") == 0.5

    class _BadLenResp:
        status = 200

        def getheader(self, name: str):
            return {
                "Content-Type": "text/html",
                "Content-Length": "not-an-int",
            }.get(name)

        def read(self, _n: int) -> bytes:
            return b"ok"

    class _BadLenConn:
        def request(self, *_a, **_kw) -> None:
            return None

        def getresponse(self):
            return _BadLenResp()

        def close(self) -> None:
            return None

    client = outbound.SafeOutboundClient(
        resolver=lambda _h, _p: ["93.184.216.34"],
        connection_factory=lambda *_a: _BadLenConn(),
    )
    with pytest.raises(outbound.OutboundFetchError):
        client.get("https://example.org/bad-length")

    # 5. Onsite parser excludes fax from phones and skips Facebook Pixel /tr URLs
    parsed_html = onsite_scraper.parse_onsite_html(
        "https://clinic-test.org",
        """
        <html><body>
          <p>Fax: (312) 555-0199</p>
          <p>Office: (312) 555-0144</p>
          <a href="https://www.facebook.com/tr?id=12345">pixel</a>
          <a href="https://www.facebook.com/clinictest">Facebook Page</a>
        </body></html>
        """,
    )
    assert "(312) 555-0199" in parsed_html.fax_numbers
    assert parsed_html.phones == ["(312) 555-0144"]
    assert parsed_html.facebook_url == "https://www.facebook.com/clinictest"

    # 6. Entity resolution checks first-initial on word boundaries, not anywhere inside words
    place = GooglePlaceRecord(
        place_id="p-init",
        name="Chicago Heart Specialists",
        formatted_address="100 Main St, Chicago, IL 60611",
        city="Chicago",
        state="IL",
        postal_code="60611",
    )
    rec = NPIRecord(
        npi="1234567890",
        entity_type="Individual",
        is_organization=False,
        display_name="Mary Smith, MD",
        first_name="Mary",
        last_name="Smith",
    )
    # "John Smith" contains letter 'm' inside 'smith', so it must NOT trigger provider_affiliation
    res = entity_resolution.evaluate_place_npi_match(
        place, rec, onsite_providers=["Dr. John Smith"]
    )
    assert "provider_affiliation" not in res.matched_signals


def test_background_run_stream_and_secret_sanitization(
    practice_client: TestClient, practice_engine, settings: Settings, monkeypatch
) -> None:
    import json

    from app.schemas.research import AllSourceDiscoveryResponse, DiscoveredLeadItem
    from app.services import discovery as discovery_service

    admin_hdrs = issue_auth_headers(practice_engine, settings, role="admin")
    practice_client.app.state.session_factory = sessionmaker(
        bind=practice_engine, autoflush=False, expire_on_commit=False
    )

    async def _fake_discover(
        request, settings=None, on_progress=None, **_kwargs
    ):  # type: ignore[no-untyped-def]
        if on_progress is not None:
            await on_progress({"stage": "sources_fetched", "maps_found": 4, "nppes_found": 3})
            await on_progress(
                {
                    "stage": "onsite_progress",
                    "sites_checked": 2,
                    "sites_total": 4,
                    "emails_found": 1,
                    "socials_found": 1,
                }
            )
        return AllSourceDiscoveryResponse(
            query_summary="Cardiology in IL, CA, US",
            source_mode="live_google_maps_npi_ai",
            google_maps_connected=True,
            ai_model_used="Rule-based check",
            from_cache=False,
            history_id="hist_bg_1",
            duplicates_removed=1,
            emails_found=1,
            strategy_version_tag="strat-v3.0-baseline",
            token_usage={"prompt_tokens": 0, "completion_tokens": 0, "estimated_cost_usd": 0.0},
            total_count=1,
            warnings=["Minor warning"],
            items=[
                DiscoveredLeadItem(
                    id="lead_bg_1",
                    facility_name="Midwest Heart Clinic",
                    name="Midwest Heart Clinic",
                    specialty="Cardiology",
                    city="Chicago",
                    state="IL",
                    country="US",
                    npi="1098765432",
                    lead_score=82.0,
                    verification_score=86.0,
                    rcm_opportunity_score=80.0,
                    tier="TIER_2_HIGH_VALUE",
                    verification_confidence=86.0,
                    match_status="VERIFIED_HIGH_CONFIDENCE",
                    ai_reasoning="Matched cleanly across sources",
                )
            ],
        )

    monkeypatch.setattr(discovery_service, "discover_all_sources", _fake_discover)

    create_resp = practice_client.post(
        "/api/v1/research/runs",
        json={
            "category": "Cardiology",
            "categories": ["Cardiology"],
            "country": "US",
            "state": "IL",
            "states": ["IL", "CA"],
            "limit": 250,
            "api_overrides": {
                "google_maps_api_key": "AIza-transient-secret-must-not-persist",
                "ai_api_key": "sk-transient-secret-must-not-persist",
            },
        },
        headers=admin_hdrs,
    )
    assert create_resp.status_code == 201
    run_id = create_resp.json()["id"]

    # Confirm plaintext api_overrides secrets were stripped from persisted DB payload
    with Session(practice_engine) as session:
        stored_run = session.get(DiscoveryRun, uuid.UUID(run_id))
        assert stored_run is not None
        assert "api_overrides" not in (stored_run.request_payload or {})

    # Unauthenticated stream request must return 401
    assert practice_client.get(f"/api/v1/research/runs/{run_id}/stream").status_code == 401

    # Nonexistent run UUID returns 404
    missing_id = "00000000-0000-4000-8000-000000000099"
    assert (
        practice_client.get(
            f"/api/v1/research/runs/{missing_id}/stream", headers=admin_hdrs
        ).status_code
        == 404
    )

    # Stream NDJSON progress until completion and check cumulative cursor + history_id summary
    with practice_client.stream(
        "GET", f"/api/v1/research/runs/{run_id}/stream", headers=admin_hdrs
    ) as stream_resp:
        assert stream_resp.status_code == 200
        events = [json.loads(line) for line in stream_resp.iter_lines() if line.strip()]

    run_events = [e["run"] for e in events if e.get("type") == "run"]
    assert run_events
    final_run = run_events[-1]
    assert final_run["status"] == "succeeded"
    assert final_run["result_summary"]["history_id"] == "hist_bg_1"
    assert final_run["result_summary"]["warnings"] == ["Minor warning"]
    assert final_run["cursor_state"]["maps_found"] == 4
    assert final_run["cursor_state"]["nppes_found"] == 3
    assert final_run["cursor_state"]["emails_found"] == 1
