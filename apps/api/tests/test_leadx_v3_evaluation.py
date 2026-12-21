"""Offline gold evaluation benchmarks measuring LeadX V3 precision, recall, and efficiency."""

from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.core import Practice
from app.models.research import LeadFeedbackEvent
from app.schemas.npi import NPIRecord
from app.schemas.research import AICrossReferenceRequest
from app.services import (
    adaptive_planner,
    ai_reasoning,
    entity_resolution,
    intelligence,
    lead_qualifier,
    scoring_calibration,
)
from app.services.google_maps import GooglePlaceRecord


def test_gold_entity_resolution_precision_recall_and_fp_rate() -> None:
    """Measure deterministic precision, recall, FP rate, and ambiguous escalation on gold pairs."""
    place_main = GooglePlaceRecord(
        place_id="g1",
        name="Midwest GI Specialists",
        formatted_address="450 N Dearborn St, Suite 100, Chicago, IL 60654",
        city="Chicago",
        state="IL",
        postal_code="60654",
        phone="(312) 555-0100",
        website_url="https://midwestgi.org",
    )

    # 4 Ground-Truth Positives (Expected: disposition == 'merge')
    npi_pos_org = NPIRecord(
        npi="1111111111",
        entity_type="Organization",
        is_organization=True,
        display_name="Midwest GI Specialists PC",
        organization_name="Midwest GI Specialists PC",
        addresses=[
            {
                "address_1": "450 N Dearborn Street",
                "address_2": "Ste 100",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60654",
                "telephone_number": "312-555-0100",
            }
        ],
    )
    npi_pos_indiv = NPIRecord(
        npi="1111111112",
        entity_type="Individual",
        is_organization=False,
        display_name="Priya Nair, MD",
        first_name="Priya",
        last_name="Nair",
        addresses=[
            {
                "address_1": "450 N Dearborn St Suite 100",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60654",
                "telephone_number": "312-555-0100",
            }
        ],
    )
    lead_a = {
        "facility_name": "Oakbrook Pain Clinic",
        "address": "1200 Jorie Blvd, Suite 210",
        "city": "Oak Brook",
        "state": "IL",
        "postal_code": "60523",
        "phone": "(630) 555-0188",
        "website_url": "https://oakbrookpain.com",
    }
    lead_b = {
        "facility_name": "Oakbrook Pain Medical Center LLC",
        "address": "1200 Jorie Boulevard Ste 210",
        "city": "Oak Brook",
        "state": "IL",
        "postal_code": "60523",
        "phone": "630-555-0188",
        "website_url": "https://www.oakbrookpain.com/contact",
    }
    lead_c = {
        "npi": "1222222222",
        "facility_name": "Heartland Cardiology",
        "address": "800 Austin Ave",
        "city": "Evanston",
        "state": "IL",
        "postal_code": "60202",
        "phone": "847-555-0144",
    }
    lead_d = {
        "npi": "1222222222",
        "facility_name": "Heartland Cardiology Care Group",
        "address": "800 Austin Avenue",
        "city": "Evanston",
        "state": "IL",
        "postal_code": "60202",
        "phone": "847-555-0144",
    }

    pos_decisions = [
        entity_resolution.evaluate_place_npi_match(place_main, npi_pos_org),
        entity_resolution.evaluate_place_npi_match(
            place_main, npi_pos_indiv, onsite_providers=["Priya Nair, MD"]
        ),
        entity_resolution.evaluate_lead_pair(lead_a, lead_b),
        entity_resolution.evaluate_lead_pair(lead_c, lead_d),
    ]

    # 5 Ground-Truth Negatives (Expected: disposition != 'merge')
    npi_neg_suite = NPIRecord(
        npi="1333333331",
        entity_type="Organization",
        is_organization=True,
        display_name="Dearborn Surgical Associates",
        organization_name="Dearborn Surgical Associates",
        addresses=[
            {
                "address_1": "450 N Dearborn St, Suite 500",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60654",
                "telephone_number": "312-555-0991",
            }
        ],
    )
    neg_domain_diff_a = {
        "facility_name": "Premier Medical Clinic",
        "address": "100 Main St",
        "city": "Chicago",
        "state": "IL",
        "website_url": "https://premierchicago.com",
    }
    neg_domain_diff_b = {
        "facility_name": "Premier Medical Group",
        "address": "100 Main St",
        "city": "Chicago",
        "state": "IL",
        "website_url": "https://premierspineclinic.com",
    }
    neg_agg_a = {
        "facility_name": "Dr. A Urology",
        "address": "200 Park Ave",
        "city": "Naperville",
        "state": "IL",
        "website_url": "https://www.zocdoc.com/doctor-a",
    }
    neg_agg_b = {
        "facility_name": "Dr. B Dermatology",
        "address": "200 Park Ave",
        "city": "Naperville",
        "state": "IL",
        "website_url": "https://www.zocdoc.com/doctor-b",
    }
    neg_state_a = {
        "facility_name": "Apex Orthopedics",
        "city": "Austin",
        "state": "TX",
        "phone": "512-555-0100",
    }
    neg_state_b = {
        "facility_name": "Apex Orthopedics",
        "city": "Chicago",
        "state": "IL",
        "phone": "512-555-0100",
    }
    npi_neg_phone_only = NPIRecord(
        npi="1333333339",
        entity_type="Organization",
        is_organization=True,
        display_name="Westside Orthopedics Ltd",
        organization_name="Westside Orthopedics Ltd",
        addresses=[
            {
                "address_1": "990 W Madison St",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60607",
                "telephone_number": "312-555-0100",
            }
        ],
    )

    neg_decisions = [
        entity_resolution.evaluate_place_npi_match(place_main, npi_neg_suite),
        entity_resolution.evaluate_lead_pair(neg_domain_diff_a, neg_domain_diff_b),
        entity_resolution.evaluate_lead_pair(neg_agg_a, neg_agg_b),
        entity_resolution.evaluate_lead_pair(neg_state_a, neg_state_b),
        entity_resolution.evaluate_place_npi_match(place_main, npi_neg_phone_only),
    ]

    # 3 Ambiguous Pairs requiring escalation instead of blind merge or blind drop
    ambig_suite_phone = NPIRecord(
        npi="1444444441",
        entity_type="Organization",
        is_organization=True,
        display_name="Midwest GI Specialists",
        organization_name="Midwest GI Specialists",
        addresses=[
            {
                "address_1": "450 N Dearborn St, Suite 220",
                "city": "Chicago",
                "state": "IL",
                "postal_code": "60654",
                "telephone_number": "312-555-0100",
            }
        ],
    )
    ambig_name_only = {
        "facility_name": "Lakefront Gastroenterology Clinic",
        "city": "Chicago",
        "state": "IL",
        "phone": "312-555-0123",
    }
    ambig_name_only_2 = {
        "facility_name": "Lakefront Gastroenterology Associates",
        "city": "Chicago",
        "state": "IL",
        "phone": "312-555-0999",
    }
    ambig_phone_only_pair_a = {"facility_name": "Clinic One", "phone": "312-555-0444"}
    ambig_phone_only_pair_b = {"facility_name": "Clinic Two", "phone": "312-555-0444"}

    ambig_decisions = [
        entity_resolution.evaluate_place_npi_match(place_main, ambig_suite_phone),
        entity_resolution.evaluate_lead_pair(ambig_name_only, ambig_name_only_2),
        entity_resolution.evaluate_lead_pair(ambig_phone_only_pair_a, ambig_phone_only_pair_b),
    ]

    tp = sum(1 for d in pos_decisions if d.disposition == "merge")
    fn = len(pos_decisions) - tp
    fp = sum(1 for d in neg_decisions if d.disposition == "merge")
    tn = len(neg_decisions) - fp

    precision = tp / max(1, tp + fp)
    recall = tp / max(1, tp + fn)
    fp_rate = fp / max(1, fp + tn)

    assert precision == 1.0
    assert recall == 1.0
    assert fp_rate == 0.0
    assert all(d.disposition == "ambiguous" and d.needs_ai_review for d in ambig_decisions)


def test_gold_qualification_identity_gate_and_calibration_improvement(practice_engine) -> None:
    """Measure RCM qualification accuracy before and after calibration on gold clinical traps."""
    new_recency = lead_qualifier.RecencyAssessment(
        is_newly_opened=True,
        enum_year=2025,
        recency_note="Confirmed opening 2025",
        recency_confidence="confirmed",
        domain_age_days=120,
    )
    est_recency = lead_qualifier.RecencyAssessment(
        is_newly_opened=False,
        enum_year=2011,
        recency_confidence="unknown",
    )

    positives = [
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=3,
            phone_type="verified_direct",
            phone_confidence=0.92,
            ownership_type="small_group_independent",
            recency=new_recency,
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
            reviews_count=5,
            google_maps_matched=True,
            website_footprint="full_site",
            address_provider_density=1,
            verified_externals=2,
            sources_reliability=0.92,
            business_status="OPERATIONAL",
            specialty="Gastroenterology",
            rcm_signals={"billing_coding_hiring": True, "prior_auth_mentions": True},
        ),
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=1,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="solo_independent",
            recency=new_recency,
            has_npi=True,
            npi_is_organization=False,
            has_phone=True,
            has_email=True,
            email_mx_valid=True,
            has_website=True,
            site_reachable=True,
            booking_cta_found=False,
            has_portal=False,
            has_ehr=False,
            reviews_count=2,
            google_maps_matched=True,
            website_footprint="minimal_booking",
            address_provider_density=1,
            verified_externals=1,
            sources_reliability=0.88,
            business_status="OPERATIONAL",
            specialty="Pain Management",
            rcm_signals={"prior_auth_mentions": True},
        ),
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=4,
            phone_type="likely_direct",
            phone_confidence=0.78,
            ownership_type="small_group_independent",
            recency=est_recency,
            has_npi=True,
            npi_is_organization=True,
            has_phone=True,
            has_email=True,
            email_mx_valid=True,
            has_website=True,
            site_reachable=True,
            booking_cta_found=False,
            has_portal=False,
            has_ehr=False,
            reviews_count=14,
            google_maps_matched=True,
            website_footprint="full_site",
            address_provider_density=1,
            verified_externals=2,
            sources_reliability=0.90,
            business_status="OPERATIONAL",
            specialty="Urology",
            rcm_signals={"new_provider_announcements": ["Welcomes Dr. Lee"]},
        ),
    ]

    negatives = [
        # Corporate chain despite verified direct line
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=8,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="corporate_chain",
            recency=est_recency,
            has_npi=True,
            npi_is_organization=True,
            has_phone=True,
            has_email=False,
            email_mx_valid=None,
            has_website=True,
            site_reachable=True,
            booking_cta_found=True,
            has_portal=True,
            has_ehr=True,
            reviews_count=250,
            google_maps_matched=True,
            website_footprint="full_site",
            address_provider_density=2,
            verified_externals=1,
            sources_reliability=0.85,
            business_status="OPERATIONAL",
        ),
        # Unverified identity with artificially high RCM cues -> strictly capped by identity gate!
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=2,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="solo_independent",
            recency=new_recency,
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
            sources_reliability=0.35,
            rcm_signals={"billing_coding_hiring": True, "prior_auth_mentions": True},
        ),
        # Permanently closed clinic
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=1,
            phone_type="fax",
            phone_confidence=0.90,
            ownership_type="solo_independent",
            recency=est_recency,
            has_npi=True,
            npi_is_organization=False,
            has_phone=True,
            has_email=False,
            email_mx_valid=None,
            has_website=False,
            site_reachable=False,
            booking_cta_found=False,
            has_portal=False,
            has_ehr=False,
            reviews_count=12,
            google_maps_matched=True,
            website_footprint="none",
            address_provider_density=1,
            verified_externals=0,
            sources_reliability=0.70,
            business_status="CLOSED_PERMANENTLY",
        ),
    ]

    threshold = 65.0
    tp = sum(1 for r in positives if r.overall_priority >= threshold)
    fp = sum(1 for r in negatives if r.overall_priority >= threshold)
    assert tp == len(positives)
    assert fp == 0
    min_pos = min(r.overall_priority for r in positives)
    max_neg = max(r.overall_priority for r in negatives)
    assert min_pos > max_neg + 15.0

    # Measure feedback-driven calibration adjustment
    with Session(practice_engine) as session:
        p = Practice(
            practice_name="Calib Gold",
            normalized_name="calib gold",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(p)
        session.flush()
        subj = intelligence.get_or_create_practice_subject(session, p.id)
        base = scoring_calibration.ensure_active_scoring_version(session)
        base_indep_w = base.weights["independence_weight"]
        p2 = Practice(
            practice_name="Calib Gold Corporate Peer",
            normalized_name="calib gold corporate peer",
            first_discovered_at=datetime.now(UTC),
        )
        session.add(p2)
        session.flush()
        subj2 = intelligence.get_or_create_practice_subject(session, p2.id)

        for subject_id, ft in (
            (subj.id, "corporate_owned_practice"),
            (subj2.id, "corporate_owned_practice"),
            (subj.id, "wrong_practice"),
            (subj.id, "disconnected_phone"),
            (subj.id, "converted_customer"),
        ):
            session.add(LeadFeedbackEvent(subject_id=subject_id, feedback_type=ft))
        session.flush()

        calibrated = scoring_calibration.calibrate_scoring_weights(
            session, min_feedback_samples=5
        )
        assert calibrated.weights["independence_weight"] > base_indep_w
        assert calibrated.identity_gate_threshold > base.identity_gate_threshold
        assert calibrated.evaluation_metrics["converted_count"] == 1

        # Verify calibrated weights produce an active measurable improvement against corporate traps
        corp_before = lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=8,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="corporate_chain",
            recency=est_recency,
            has_npi=True,
            npi_is_organization=True,
            has_phone=True,
            has_email=False,
            email_mx_valid=None,
            has_website=True,
            site_reachable=True,
            booking_cta_found=True,
            has_portal=True,
            has_ehr=True,
            reviews_count=250,
            google_maps_matched=True,
            website_footprint="full_site",
            address_provider_density=2,
            verified_externals=1,
            sources_reliability=0.85,
            scoring_weights=base.weights,
            identity_gate_threshold=base.identity_gate_threshold,
            scoring_version=base.version_tag,
        )
        corp_after = lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=8,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="corporate_chain",
            recency=est_recency,
            has_npi=True,
            npi_is_organization=True,
            has_phone=True,
            has_email=False,
            email_mx_valid=None,
            has_website=True,
            site_reachable=True,
            booking_cta_found=True,
            has_portal=True,
            has_ehr=True,
            reviews_count=250,
            google_maps_matched=True,
            website_footprint="full_site",
            address_provider_density=2,
            verified_externals=1,
            sources_reliability=0.85,
            scoring_weights=calibrated.weights,
            identity_gate_threshold=calibrated.identity_gate_threshold,
            scoring_version=calibrated.version_tag,
        )
        assert corp_after.overall_priority < corp_before.overall_priority


def test_gold_token_efficiency_and_bandit_source_pruning(monkeypatch) -> None:
    """Measure real token/cost & source-call reduction vs un-gated naive baseline."""
    called_tokens: list[tuple[str, int]] = []

    class _FakeRes:
        status_code = 200

        def json(self) -> dict:
            return {
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {
                                    "text": (
                                        '{"verification_confidence": 85.0, '
                                        '"match_status": "VERIFIED_HIGH_CONFIDENCE", '
                                        '"ai_reasoning": "OK", "discrepancies": [], '
                                        '"detected_ehr_tech": [], '
                                        '"detected_patient_portal": null, '
                                        '"b2b_sales_angle": "RCM"}'
                                    )
                                }
                            ]
                        }
                    }
                ],
                "usageMetadata": {"promptTokenCount": 240, "candidatesTokenCount": 70},
            }

    def _mock_post(client, method, url, **kwargs):  # type: ignore[no-untyped-def]
        body = kwargs.get("json") or {}
        prompt_len = len(str(body.get("contents") or ""))
        called_tokens.append((url, prompt_len))
        return _FakeRes()

    monkeypatch.setattr(ai_reasoning.outbound_guard, "guarded_sync_request", _mock_post)
    settings = Settings(
        APP_ENV="test",
        DATABASE_URL="sqlite:///:memory:",
        REDIS_URL="redis://:pass@localhost:6379/0",
        GEMINI_API_KEY="AIzaBenchmarkFakeKey0000000000000000",
    )

    # Cohort of 10 leads:
    # 5 deterministic high-confidence leads + 2 chain/closed exclusions + 2 routine + 1 conflict
    cohort = (
        [("skip_det", 92.0, 86.0, 0, None, "OPERATIONAL", True, True)] * 5
        + [("skip_chain", 70.0, 70.0, 0, "Concentra", "OPERATIONAL", True, True)] * 2
        + [("routine", 68.0, 62.0, 0, None, "OPERATIONAL", True, True)] * 2
        + [("complex", 60.0, 58.0, 2, None, "OPERATIONAL", True, True)]
    )

    # Naive baseline: calls LLM on all 10 leads with verbose samples
    naive_tokens = 10 * 310
    adaptive_tokens = 0
    adaptive_cost = 0.0
    for idx, (_tag, id_c, ct_c, disc, chain, st, has_txt, has_npi) in enumerate(cohort):
        tier, _ = adaptive_planner.classify_ai_task_complexity(
            identity_confidence=id_c,
            contact_confidence=ct_c,
            discrepancies_count=disc,
            entity_resolution_confidence=0.50 if disc >= 2 else 0.85,
            business_status=st,
            chain_matched=chain,
            has_website_text=has_txt,
            has_npi=has_npi,
        )
        if tier == "skip":
            continue
        res = ai_reasoning.execute_ai_cross_reference(
            AICrossReferenceRequest(
                practice_name=f"Clinic {idx}",
                website_text_sample="Clinical text " * 120,
                task_complexity="complex" if tier == "complex" else "routine",
            ),
            settings,
        )
        adaptive_tokens += res.prompt_tokens + res.completion_tokens
        adaptive_cost += res.estimated_cost_usd

    token_savings_ratio = 1.0 - (adaptive_tokens / naive_tokens)
    # 7 out of 10 leads bypassed LLM deterministically -> >= 65% measured token reduction
    assert len(called_tokens) == 3
    assert token_savings_ratio >= 0.65
    assert adaptive_cost > 0.0

    # Source pruning: 6 confirmed leads + degraded DuckDuckGo source eliminated cleanly
    stats = {
        "Bing Search": {"alpha": 14.0, "beta": 2.0, "cost_usd": 0.002, "latency_ms": 900.0},
        "DuckDuckGo Search": {"alpha": 2.0, "beta": 14.0, "cost_usd": 0.002, "latency_ms": 2200.0},
    }
    naive_dir_calls = 10 * 2  # 20 directory calls
    adaptive_dir_calls = 0
    for i in range(10):
        confirmed = i < 6
        plan = adaptive_planner.select_next_sources(
            candidate_sources=["Bing Search", "DuckDuckGo Search"],
            missing_fields={"reviews"} if confirmed else {"directories", "provider_affiliation"},
            known_fields=(
                {"official_website", "phone", "address", "provider_affiliation"}
                if confirmed
                else {"official_website"}
            ),
            identity_confidence=91.0 if confirmed else 65.0,
            contact_confidence=85.0 if confirmed else 60.0,
            source_stats=stats,
        )
        adaptive_dir_calls += len(plan.selected_sources)

    # 6 confirmed leads made 0 calls; remaining 4 skipped degraded DuckDuckGo -> 4 vs 20 (-80%)
    assert adaptive_dir_calls == 4
    assert naive_dir_calls - adaptive_dir_calls == 16
