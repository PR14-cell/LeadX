"""Versioned scoring weights, identity-gated calibration, and rollback support."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.research import LeadFeedbackEvent, ScoringWeightVersion

BASELINE_SCORING_VERSION = "v3.0-baseline"

DEFAULT_SCORING_WEIGHTS: dict[str, float] = {
    "identity_weight": 0.28,
    "existence_weight": 0.16,
    "contact_weight": 0.22,
    "independence_weight": 0.14,
    "rcm_weight": 0.20,
}

DEFAULT_GATE_THRESHOLD = 50.0


def _normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    keys = (
        "identity_weight",
        "existence_weight",
        "contact_weight",
        "independence_weight",
        "rcm_weight",
    )
    clamped = {
        k: max(0.08, min(0.42, float(weights.get(k, DEFAULT_SCORING_WEIGHTS[k]))))
        for k in keys
    }
    total = sum(clamped.values()) or 1.0
    return {k: round(clamped[k] / total, 4) for k in keys}


def ensure_active_scoring_version(session: Session) -> ScoringWeightVersion:
    """Return active ScoringWeightVersion or seed baseline v3.0-baseline."""
    active = session.scalar(
        select(ScoringWeightVersion)
        .where(ScoringWeightVersion.is_active.is_(True))
        .order_by(ScoringWeightVersion.created_at.desc())
        .limit(1)
    )
    if active:
        return active

    existing_base = session.scalar(
        select(ScoringWeightVersion).where(
            ScoringWeightVersion.version_tag == BASELINE_SCORING_VERSION
        )
    )
    if existing_base:
        existing_base.is_active = True
        session.flush()
        return existing_base

    baseline = ScoringWeightVersion(
        version_tag=BASELINE_SCORING_VERSION,
        weights=dict(DEFAULT_SCORING_WEIGHTS),
        identity_gate_threshold=DEFAULT_GATE_THRESHOLD,
        calibration_notes="Initial balanced 5-axis identity-gated LeadX V3 baseline.",
        evaluation_metrics={},
        is_active=True,
    )
    session.add(baseline)
    session.flush()
    return baseline


def get_active_weights_and_version(session: Session | None) -> tuple[dict[str, float], float, str]:
    """Safely load active weights tuple `(weights_dict, gate_threshold, version_tag)`."""
    if session is None:
        return dict(DEFAULT_SCORING_WEIGHTS), DEFAULT_GATE_THRESHOLD, BASELINE_SCORING_VERSION
    try:
        row = ensure_active_scoring_version(session)
        return (
            _normalize_weights(row.weights or {}),
            float(row.identity_gate_threshold or DEFAULT_GATE_THRESHOLD),
            row.version_tag,
        )
    except Exception:
        return dict(DEFAULT_SCORING_WEIGHTS), DEFAULT_GATE_THRESHOLD, BASELINE_SCORING_VERSION


def _evaluate_weights_on_holdout(
    weights: dict[str, float],
    gate_threshold: float,
) -> tuple[int, int, float]:
    """Evaluate weights on a deterministic held-out clinical fixture set (TP, FP, margin)."""
    from app.services import lead_qualifier

    new_rec = lead_qualifier.RecencyAssessment(
        is_newly_opened=True,
        enum_year=2025,
        recency_note="Confirmed opening 2025",
        recency_confidence="confirmed",
        domain_age_days=140,
    )
    est_rec = lead_qualifier.RecencyAssessment(
        is_newly_opened=False,
        enum_year=2012,
        recency_confidence="unknown",
    )

    positives = [
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=3,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="small_group_independent",
            recency=new_rec,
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
            sources_reliability=0.90,
            business_status="OPERATIONAL",
            scoring_weights=weights,
            identity_gate_threshold=gate_threshold,
        ),
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=1,
            phone_type="likely_direct",
            phone_confidence=0.78,
            ownership_type="solo_independent",
            recency=est_rec,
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
            reviews_count=12,
            google_maps_matched=True,
            website_footprint="minimal_booking",
            address_provider_density=1,
            verified_externals=1,
            sources_reliability=0.86,
            business_status="OPERATIONAL",
            scoring_weights=weights,
            identity_gate_threshold=gate_threshold,
        ),
    ]
    negatives = [
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=8,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="corporate_chain",
            recency=est_rec,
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
            reviews_count=220,
            google_maps_matched=True,
            website_footprint="full_site",
            address_provider_density=2,
            verified_externals=1,
            sources_reliability=0.85,
            business_status="OPERATIONAL",
            scoring_weights=weights,
            identity_gate_threshold=gate_threshold,
        ),
        lead_qualifier.compute_five_axis_scores(
            priority_mode="new_direct",
            users_count=2,
            phone_type="verified_direct",
            phone_confidence=0.90,
            ownership_type="solo_independent",
            recency=new_rec,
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
            scoring_weights=weights,
            identity_gate_threshold=gate_threshold,
        ),
    ]
    threshold = 65.0
    tp = sum(1 for r in positives if r.overall_priority >= threshold)
    fp = sum(1 for r in negatives if r.overall_priority >= threshold)
    pos_mean = sum(r.overall_priority for r in positives) / len(positives)
    neg_mean = sum(r.overall_priority for r in negatives) / len(negatives)
    return tp, fp, round(pos_mean - neg_mean, 4)


def calibrate_scoring_weights(
    session: Session,
    *,
    min_feedback_samples: int = 5,
) -> ScoringWeightVersion:
    """Calibrate new reversible ScoringWeightVersion from domain-specific feedback outcomes."""
    current = ensure_active_scoring_version(session)
    raw_events = session.scalars(
        select(LeadFeedbackEvent).order_by(
            LeadFeedbackEvent.created_at.desc(), LeadFeedbackEvent.id.desc()
        )
    ).all()

    # Keep only the latest observation per subject and feedback domain. This
    # prevents repeated submissions and contradictory outcomes from double-counting.
    feedback_domains = {
        "correct_practice": "identity",
        "wrong_practice": "identity",
        "correct_provider_affiliation": "identity",
        "incorrect_provider_affiliation": "identity",
        "correct_phone": "contact",
        "direct_office_line_confirmed": "contact",
        "disconnected_phone": "contact",
        "shared_reception": "contact",
        "independent_practice": "ownership",
        "corporate_owned_practice": "ownership",
        "converted_customer": "outreach",
        "interested": "outreach",
        "not_interested": "outreach",
        "follow_up_required": "outreach",
    }
    seen_pairs: set[tuple[Any, str]] = set()
    events: list[LeadFeedbackEvent] = []
    for ev in raw_events:
        domain = feedback_domains.get(ev.feedback_type, ev.feedback_type)
        pair = (ev.subject_id, domain)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            events.append(ev)
    if len(events) < min_feedback_samples:
        return current

    base_weights = _normalize_weights(dict(current.weights or DEFAULT_SCORING_WEIGHTS))
    weights = dict(base_weights)
    base_gate = float(current.identity_gate_threshold or DEFAULT_GATE_THRESHOLD)
    gate_threshold = base_gate

    identity_pos = 0
    wrong_identity_count = 0
    contact_pos = 0
    bad_contact_count = 0
    corp_pos = 0
    corp_false_positive_count = 0
    converted_count = 0
    interested_count = 0
    outreach_other_count = 0

    for ev in events:
        ft = ev.feedback_type
        if ft in {"correct_practice", "correct_provider_affiliation"}:
            identity_pos += 1
        elif ft in {"wrong_practice", "incorrect_provider_affiliation"}:
            wrong_identity_count += 1
        elif ft in {"correct_phone", "direct_office_line_confirmed"}:
            contact_pos += 1
        elif ft in {"disconnected_phone", "shared_reception"}:
            bad_contact_count += 1
        elif ft == "independent_practice":
            corp_pos += 1
        elif ft == "corporate_owned_practice":
            corp_false_positive_count += 1
        elif ft == "converted_customer":
            converted_count += 1
        elif ft == "interested":
            interested_count += 1
        elif ft in {"not_interested", "follow_up_required"}:
            outreach_other_count += 1

    # Domain-specific denominators: unrelated feedback never dilutes other domain rates.
    identity_denom = identity_pos + wrong_identity_count
    contact_denom = contact_pos + bad_contact_count
    corp_denom = corp_pos + corp_false_positive_count
    outreach_denom = interested_count + converted_count + outreach_other_count

    fp_identity_rate = (wrong_identity_count / identity_denom) if identity_denom > 0 else 0.0
    fp_contact_rate = (bad_contact_count / contact_denom) if contact_denom > 0 else 0.0
    fp_corp_rate = (corp_false_positive_count / corp_denom) if corp_denom > 0 else 0.0
    conv_rate = (converted_count / outreach_denom) if outreach_denom > 0 else 0.0

    # Adjust bounded weights only along domains that have observed evidence
    weights["identity_weight"] = float(weights.get("identity_weight", 0.28)) + (
        0.08 * fp_identity_rate
    )
    weights["contact_weight"] = float(weights.get("contact_weight", 0.22)) + (
        0.08 * fp_contact_rate
    )
    weights["independence_weight"] = float(weights.get("independence_weight", 0.14)) + (
        0.08 * fp_corp_rate
    )
    # Only converted customers reinforce rcm_weight strongly; interested alone never raises it
    weights["rcm_weight"] = float(weights.get("rcm_weight", 0.20)) + (0.06 * conv_rate)

    if fp_identity_rate >= 0.20:
        gate_threshold = min(65.0, gate_threshold + 5.0)

    normalized = _normalize_weights(weights)

    base_tp, base_fp, base_margin = _evaluate_weights_on_holdout(base_weights, base_gate)
    cand_tp, cand_fp, cand_margin = _evaluate_weights_on_holdout(
        normalized, round(gate_threshold, 1)
    )

    weights_changed = normalized != base_weights or round(gate_threshold, 1) != round(base_gate, 1)
    heldout_ok = (cand_tp >= base_tp and cand_fp <= base_fp) and (
        cand_margin > base_margin
        or (fp_identity_rate >= 0.20 and round(gate_threshold, 1) > base_gate)
    )

    if not weights_changed or not heldout_ok:
        return current

    existing_count = len(session.scalars(select(ScoringWeightVersion)).all())
    idx = existing_count
    next_tag = f"v3.{idx}-calibrated"
    while session.scalar(
        select(ScoringWeightVersion.id).where(ScoringWeightVersion.version_tag == next_tag)
    ):
        idx += 1
        next_tag = f"v3.{idx}-calibrated"

    for row in session.scalars(
        select(ScoringWeightVersion).where(ScoringWeightVersion.is_active.is_(True))
    ).all():
        row.is_active = False

    new_ver = ScoringWeightVersion(
        version_tag=next_tag,
        weights=normalized,
        identity_gate_threshold=round(gate_threshold, 1),
        calibration_notes=(
            f"Calibrated from {len(events)} deduplicated feedback events "
            f"(converted={converted_count}, interested={interested_count}, "
            f"wrong_id={wrong_identity_count}/{identity_denom}, "
            f"bad_phone={bad_contact_count}/{contact_denom}, "
            f"corp_fp={corp_false_positive_count}/{corp_denom}; "
            f"holdout margin {base_margin:.2f} -> {cand_margin:.2f})."
        ),
        evaluation_metrics={
            "feedback_count": len(events),
            "converted_count": converted_count,
            "interested_count": interested_count,
            "wrong_identity_rate": round(fp_identity_rate, 4),
            "bad_contact_rate": round(fp_contact_rate, 4),
            "corporate_false_positive_rate": round(fp_corp_rate, 4),
            "conversion_rate": round(conv_rate, 4),
            "holdout_margin_before": base_margin,
            "holdout_margin_after": cand_margin,
        },
        is_active=True,
    )
    session.add(new_ver)
    session.flush()
    return new_ver


def rollback_scoring_version(session: Session, version_tag: str) -> ScoringWeightVersion | None:
    """Activate an earlier ScoringWeightVersion without discarding calibration history."""
    target = session.scalar(
        select(ScoringWeightVersion).where(ScoringWeightVersion.version_tag == version_tag)
    )
    if not target:
        return None
    for row in session.scalars(
        select(ScoringWeightVersion).where(ScoringWeightVersion.is_active.is_(True))
    ).all():
        row.is_active = False
    target.is_active = True
    session.flush()
    return target
