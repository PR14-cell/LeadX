"""Versioned scoring weights, identity-gated calibration, and rollback support."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.core import Practice
from app.models.research import LeadFeedbackEvent, ResearchSubject, ScoringWeightVersion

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


def calibrate_scoring_weights(
    session: Session,
    *,
    min_feedback_samples: int = 5,
) -> ScoringWeightVersion:
    """Calibrate new reversible ScoringWeightVersion from real outreach & verification feedback."""
    current = ensure_active_scoring_version(session)
    events = session.scalars(select(LeadFeedbackEvent)).all()
    if len(events) < min_feedback_samples:
        return current

    weights = dict(current.weights or DEFAULT_SCORING_WEIGHTS)
    gate_threshold = float(current.identity_gate_threshold or DEFAULT_GATE_THRESHOLD)

    wrong_identity_count = 0
    bad_contact_count = 0
    corp_false_positive_count = 0
    converted_count = 0
    interested_count = 0

    for ev in events:
        ft = ev.feedback_type
        if ft in {"wrong_practice", "incorrect_provider_affiliation"}:
            wrong_identity_count += 1
        elif ft in {"disconnected_phone", "shared_reception"}:
            bad_contact_count += 1
        elif ft == "corporate_owned_practice":
            corp_false_positive_count += 1
        elif ft == "converted_customer":
            converted_count += 1
        elif ft == "interested":
            # Track interest separately without conflating with conversion
            interested_count += 1

    total_n = max(1, len(events))
    fp_identity_rate = wrong_identity_count / total_n
    fp_contact_rate = bad_contact_count / total_n
    fp_corp_rate = corp_false_positive_count / total_n
    conv_rate = converted_count / total_n

    # Adjust bounded weights based on observed error modes
    weights["identity_weight"] = float(weights.get("identity_weight", 0.28)) + (
        0.08 * fp_identity_rate
    )
    weights["contact_weight"] = float(weights.get("contact_weight", 0.22)) + (
        0.08 * fp_contact_rate
    )
    weights["independence_weight"] = float(weights.get("independence_weight", 0.14)) + (
        0.08 * fp_corp_rate
    )
    # Only converted customers reinforce rcm_weight strongly; interested stays mild
    weights["rcm_weight"] = float(weights.get("rcm_weight", 0.20)) + (0.06 * conv_rate)

    if fp_identity_rate >= 0.20:
        gate_threshold = min(65.0, gate_threshold + 5.0)

    normalized = _normalize_weights(weights)

    # Check mean scores on converted vs wrong practices for evaluation snapshot
    subject_ids = {ev.subject_id for ev in events}
    practice_scores: dict[Any, float] = {}
    if subject_ids:
        rows = session.execute(
            select(ResearchSubject.id, Practice.rcm_opportunity_score)
            .join(Practice, Practice.id == ResearchSubject.practice_id)
            .where(ResearchSubject.id.in_(subject_ids))
        ).all()
        for sid, rcm in rows:
            if rcm is not None:
                practice_scores[sid] = float(rcm)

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
            f"Calibrated from {len(events)} feedback events "
            f"(converted={converted_count}, interested={interested_count}, "
            f"wrong_id={wrong_identity_count}, bad_phone={bad_contact_count}, "
            f"corp_fp={corp_false_positive_count})."
        ),
        evaluation_metrics={
            "feedback_count": len(events),
            "converted_count": converted_count,
            "interested_count": interested_count,
            "wrong_identity_rate": round(fp_identity_rate, 4),
            "bad_contact_rate": round(fp_contact_rate, 4),
            "corporate_false_positive_rate": round(fp_corp_rate, 4),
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
