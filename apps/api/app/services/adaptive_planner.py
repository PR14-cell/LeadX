"""Adaptive discovery planner: contextual bandit source selection, token tiering, and strategies."""

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.research import (
    DiscoveryRun,
    LeadFeedbackEvent,
    ResearchCacheEntry,
    ResearchSource,
    StrategyConfig,
)
from app.services import intelligence as intelligence_service

BASELINE_STRATEGY_TAG = "strat-v3.0-baseline"

DEFAULT_SOURCE_PRIORS: dict[str, dict[str, float]] = {
    "CMS NPI Registry": {"alpha": 9.0, "beta": 1.0, "cost_usd": 0.0, "latency_ms": 420.0},
    "Google Maps Places API": {"alpha": 8.5, "beta": 1.5, "cost_usd": 0.032, "latency_ms": 580.0},
    "Onsite Website Scraper": {"alpha": 7.5, "beta": 2.0, "cost_usd": 0.001, "latency_ms": 900.0},
    "RDAP Domain Registry": {"alpha": 7.0, "beta": 2.0, "cost_usd": 0.0, "latency_ms": 380.0},
    "Bing Search": {"alpha": 5.5, "beta": 3.0, "cost_usd": 0.002, "latency_ms": 1100.0},
    "DuckDuckGo Search": {"alpha": 4.5, "beta": 3.5, "cost_usd": 0.002, "latency_ms": 1200.0},
}

DEFAULT_DECISION_THRESHOLDS: dict[str, float] = {
    "early_stop_identity": 86.0,
    "early_stop_contact": 80.0,
    "ambiguous_ai_trigger_high": 85.0,
    "complex_conflict_count": 2.0,
    "min_source_posterior": 0.28,
}

# Target information gaps addressed by each source
SOURCE_CAPABILITIES: dict[str, set[str]] = {
    "CMS NPI Registry": {"identity", "npi", "specialty", "provider_affiliation", "enum_date"},
    "Google Maps Places API": {"existence", "address", "phone", "reviews", "official_website"},
    "Onsite Website Scraper": {
        "email",
        "phone_type",
        "provider_affiliation",
        "billing_coding_hiring",
        "prior_auth",
        "ehr",
    },
    "RDAP Domain Registry": {"domain_age"},
    "Bing Search": {"official_website", "provider_affiliation", "activity_signals", "directories"},
    "DuckDuckGo Search": {"official_website", "provider_affiliation", "directories"},
}

# Approximate per-1M-token USD pricing table for cost estimation
_MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.5-pro": (1.25, 5.00),
    "gemini-1.5-pro": (1.25, 5.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4o": (2.50, 10.00),
}

AiTier = Literal["skip", "routine", "complex"]


@dataclass
class SourcePlanDecision:
    """Ranked verification sources to query next alongside early-stop/skip diagnostics."""

    selected_sources: list[str] = field(default_factory=list)
    skipped_redundant: list[str] = field(default_factory=list)
    stop_reason: str | None = None
    scores_by_source: dict[str, float] = field(default_factory=dict)
    targeted_queries: list[str] = field(default_factory=list)


def estimate_token_cost_usd(
    model_name: str | None, prompt_tokens: int, completion_tokens: int
) -> float:
    """Estimate USD LLM cost from prompt/completion token counts."""
    if prompt_tokens <= 0 and completion_tokens <= 0:
        return 0.0
    lower = (model_name or "").lower()
    in_rate, out_rate = (0.30, 1.20)
    for key, rates in _MODEL_PRICING_PER_1M.items():
        if key in lower:
            in_rate, out_rate = rates
            break
    cost = (max(0, prompt_tokens) * in_rate + max(0, completion_tokens) * out_rate) / 1_000_000.0
    return round(cost, 6)


def ensure_active_strategy(session: Session) -> StrategyConfig:
    """Return active StrategyConfig or seed reversible baseline strategy."""
    active = session.scalar(
        select(StrategyConfig)
        .where(StrategyConfig.is_active.is_(True))
        .order_by(StrategyConfig.created_at.desc())
        .limit(1)
    )
    if active:
        return active

    existing = session.scalar(
        select(StrategyConfig).where(StrategyConfig.version_tag == BASELINE_STRATEGY_TAG)
    )
    if existing:
        existing.is_active = True
        session.flush()
        return existing

    strategy = StrategyConfig(
        version_tag=BASELINE_STRATEGY_TAG,
        description="Initial LeadX V3 contextual bandit source priors and confidence thresholds.",
        source_priors=dict(DEFAULT_SOURCE_PRIORS),
        decision_thresholds=dict(DEFAULT_DECISION_THRESHOLDS),
        is_active=True,
        is_baseline=True,
        parent_version_tag=None,
        metrics_snapshot={},
    )
    session.add(strategy)
    session.flush()
    return strategy


def rollback_strategy(session: Session, version_tag: str) -> StrategyConfig | None:
    """Restore an earlier StrategyConfig safely without altering code or security controls."""
    target = session.scalar(select(StrategyConfig).where(StrategyConfig.version_tag == version_tag))
    if not target:
        return None
    for row in session.scalars(
        select(StrategyConfig).where(StrategyConfig.is_active.is_(True))
    ).all():
        row.is_active = False
    target.is_active = True
    session.flush()
    return target


def record_source_observation(
    session: Session | None,
    *,
    source_name: str,
    verified_useful: bool,
    latency_ms: int = 0,
    cost_usd: float = 0.0,
) -> ResearchSource | None:
    """Update Beta(alpha, beta) source reliability & EMA cost/latency from real outcomes."""
    if session is None:
        return None
    source = intelligence_service.ensure_research_source(session, source_name)
    if verified_useful:
        source.alpha_success = round(min(200.0, float(source.alpha_success or 4.0) + 1.0), 3)
    else:
        source.beta_failure = round(min(200.0, float(source.beta_failure or 1.0) + 1.0), 3)

    if latency_ms > 0:
        prev_lat = float(source.avg_latency_ms or latency_ms)
        source.avg_latency_ms = round(prev_lat * 0.75 + latency_ms * 0.25, 1)
    if cost_usd > 0.0:
        prev_cost = float(source.avg_cost_usd or cost_usd)
        source.avg_cost_usd = round(prev_cost * 0.75 + cost_usd * 0.25, 6)

    alpha = float(source.alpha_success or 4.0)
    beta = float(source.beta_failure or 1.0)
    ratio = alpha / max(1.0, alpha + beta)
    if ratio >= 0.45:
        source.health_status = "healthy"
    elif ratio >= 0.25:
        source.health_status = "degraded"
    else:
        source.health_status = "paused"
    session.flush()
    return source


def load_source_stats(session: Session | None) -> dict[str, dict[str, float]]:
    """Load persistent source posteriors combined with defaults for planning."""
    stats = {k: dict(v) for k, v in DEFAULT_SOURCE_PRIORS.items()}
    if session is None:
        return stats
    try:
        rows = session.scalars(select(ResearchSource)).all()
        for row in rows:
            stats[row.name] = {
                "alpha": float(row.alpha_success or 4.0),
                "beta": float(row.beta_failure or 1.0),
                "cost_usd": float(row.avg_cost_usd or 0.0),
                "latency_ms": float(row.avg_latency_ms or 500.0),
            }
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Failed to load persisted source stats; using priors (%s).",
            type(exc).__name__,
        )
    return stats


def is_cache_entry_fresh(
    session: Session | None,
    *,
    subject_id: Any,
    source_id: Any,
    stale_after_days: int = 14,
) -> bool:
    """Return True if a persisted ResearchCacheEntry is non-expired within stale_after_days."""
    if session is None or not subject_id or not source_id:
        return False
    now = datetime.now(UTC)
    row = session.scalar(
        select(ResearchCacheEntry)
        .where(
            ResearchCacheEntry.subject_id == subject_id,
            ResearchCacheEntry.source_id == source_id,
        )
        .order_by(ResearchCacheEntry.last_collected_at.desc())
        .limit(1)
    )
    if not row:
        return False
    exp = row.expires_at
    if exp is not None:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=UTC)
        return exp > now
    fetched = row.last_collected_at
    if fetched is None:
        return False
    if fetched.tzinfo is None:
        fetched = fetched.replace(tzinfo=UTC)
    return (now - fetched) < timedelta(days=stale_after_days)


def build_provider_followup_query(
    *,
    provider_name: str | None,
    facility_name: str | None,
    city: str | None,
    state: str | None,
) -> str | None:
    """Build targeted disambiguation search query when website lacks NPPES clinician mention."""
    if not provider_name or not facility_name:
        return None
    clean_prov = re.sub(r"\([^)]*\)", "", provider_name).strip()
    clean_prov = re.sub(r"^(?:dr|prof)\.?\s+", "", clean_prov, flags=re.IGNORECASE).strip()
    clean_prov = re.sub(
        r",?\s*\b(?:MD|DO|DDS|DMD|NP|PA|PA-C|PHARMD|FACS)\b\.?",
        "",
        clean_prov,
        flags=re.IGNORECASE,
    ).strip()
    if len(clean_prov) < 3:
        return None
    loc_bits = " ".join(p for p in (city, state) if p)
    return f'"{clean_prov}" "{facility_name.strip()}" {loc_bits}'.strip()


def select_next_sources(
    *,
    candidate_sources: list[str],
    missing_fields: set[str],
    known_fields: set[str],
    identity_confidence: float,
    contact_confidence: float,
    source_stats: dict[str, dict[str, float]] | None = None,
    thresholds: dict[str, float] | None = None,
    provider_name: str | None = None,
    facility_name: str | None = None,
    city: str | None = None,
    state: str | None = None,
) -> SourcePlanDecision:
    """Select next best sources using Beta-Bernoulli UCB + gap VoI + redundant source skipping."""
    cfg = thresholds or DEFAULT_DECISION_THRESHOLDS
    stats = source_stats or DEFAULT_SOURCE_PRIORS

    early_id = float(cfg.get("early_stop_identity", 86.0))
    early_contact = float(cfg.get("early_stop_contact", 80.0))
    min_posterior = float(cfg.get("min_source_posterior", 0.22))

    # Confidence early-stop: avoid redundant lookups when high-value info is already confirmed
    if (
        identity_confidence >= early_id
        and contact_confidence >= early_contact
        and not (missing_fields & {"email", "official_website", "provider_affiliation"})
    ):
        return SourcePlanDecision(
            selected_sources=[],
            skipped_redundant=list(candidate_sources),
            stop_reason=(
                f"Early stop: identity ({identity_confidence:.0f}) and contact "
                f"({contact_confidence:.0f}) thresholds met cleanly."
            ),
        )

    skipped: list[str] = []
    scored: list[tuple[float, str]] = []

    website_verified_all = {
        "official_website",
        "phone",
        "address",
        "provider_affiliation",
    }.issubset(known_fields)

    total_trials = sum(
        float(s.get("alpha", 4.0)) + float(s.get("beta", 1.0)) for s in stats.values()
    )
    log_n = math.log(max(2.0, total_trials))

    for src in candidate_sources:
        # Never scrape extra web directories when official website already confirmed core info
        if src in {"Bing Search", "DuckDuckGo Search"} and website_verified_all:
            skipped.append(src)
            continue

        caps = SOURCE_CAPABILITIES.get(src, set())
        overlap_count = len(caps & missing_fields)
        if missing_fields and overlap_count == 0:
            skipped.append(src)
            continue

        st = stats.get(src, {"alpha": 4.0, "beta": 1.0, "cost_usd": 0.005, "latency_ms": 600.0})
        alpha = float(st.get("alpha", 4.0))
        beta = float(st.get("beta", 1.0))
        trials = max(1.0, alpha + beta)
        posterior_mean = alpha / trials
        if posterior_mean < min_posterior and trials >= 8.0:
            skipped.append(src)
            continue

        ucb_bonus = min(0.18, math.sqrt((2.0 * log_n) / trials) * 0.12)
        info_gain = 1.0 + (overlap_count * 0.35)
        cost_penalty = min(0.25, float(st.get("cost_usd", 0.0)) * 3.0)
        latency_penalty = min(0.18, float(st.get("latency_ms", 500.0)) / 12000.0)
        utility = round(
            (posterior_mean + ucb_bonus) * info_gain - cost_penalty - latency_penalty,
            4,
        )
        scored.append((utility, src))

    scored.sort(key=lambda item: item[0], reverse=True)
    targeted: list[str] = []
    if (
        "provider_affiliation" in missing_fields
        and "official_website" in known_fields
        and provider_name
        and facility_name
    ):
        q = build_provider_followup_query(
            provider_name=provider_name,
            facility_name=facility_name,
            city=city,
            state=state,
        )
        if q:
            targeted.append(q)

    return SourcePlanDecision(
        selected_sources=[src for _, src in scored],
        skipped_redundant=skipped,
        stop_reason=None,
        scores_by_source={src: score for score, src in scored},
        targeted_queries=targeted,
    )


def classify_ai_task_complexity(
    *,
    identity_confidence: float,
    contact_confidence: float,
    discrepancies_count: int,
    entity_resolution_confidence: float | None,
    business_status: str | None,
    chain_matched: str | None,
    has_website_text: bool,
    has_npi: bool,
    ambiguous_threshold: float = 85.0,
) -> tuple[AiTier, str]:
    """Route leads deterministically to skip LLM, routine fast model, or complex escalation."""
    if chain_matched or business_status == "CLOSED_PERMANENTLY":
        return "skip", "Deterministic exclusion (chain or permanently closed)"

    # Complex conflicts / ambiguous identity always route to capable escalation tier
    if discrepancies_count >= 2 or (
        entity_resolution_confidence is not None and entity_resolution_confidence < 0.62
    ):
        return (
            "complex",
            "Escalate to capable model for multi-source conflict or ambiguous match",
        )

    # High-confidence deterministic agreements skip LLM calls completely to save tokens
    if (
        identity_confidence >= ambiguous_threshold
        and contact_confidence >= 76.0
        and discrepancies_count == 0
    ):
        return "skip", "Deterministic agreement met confidence threshold; skipped LLM"

    if not has_website_text and not has_npi and discrepancies_count == 0:
        return "skip", "Insufficient textual/registry evidence to justify LLM call"

    return "routine", "Use fast model for structured ownership/clue extraction"


def evaluate_and_adapt_strategy(
    session: Session,
    *,
    min_feedback_samples: int = 4,
) -> StrategyConfig:
    """Measure source posteriors & outcomes and publish a bounded, reversible StrategyConfig."""
    current = ensure_active_strategy(session)
    raw_events = session.scalars(select(LeadFeedbackEvent)).all()
    if len(raw_events) < min_feedback_samples:
        return current

    # Deduplicate identical (subject_id, feedback_type) submissions so spam cannot skew strategy
    seen_pairs: set[tuple[Any, str]] = set()
    events: list[LeadFeedbackEvent] = []
    for ev in raw_events:
        pair = (ev.subject_id, ev.feedback_type)
        if pair not in seen_pairs:
            seen_pairs.add(pair)
            events.append(ev)

    unique_subjects = {ev.subject_id for ev in events}

    sources = session.scalars(select(ResearchSource)).all()
    runs = session.scalars(
        select(DiscoveryRun).order_by(DiscoveryRun.started_at.desc()).limit(25)
    ).all()

    updated_priors: dict[str, dict[str, float]] = {
        k: dict(v) for k, v in (current.source_priors or DEFAULT_SOURCE_PRIORS).items()
    }
    for src in sources:
        updated_priors[src.name] = {
            "alpha": round(float(src.alpha_success or 4.0), 3),
            "beta": round(float(src.beta_failure or 1.0), 3),
            "cost_usd": round(float(src.avg_cost_usd or 0.0), 6),
            "latency_ms": round(float(src.avg_latency_ms or 500.0), 1),
        }

    thresholds = dict(current.decision_thresholds or DEFAULT_DECISION_THRESHOLDS)
    identity_events = [
        ev
        for ev in events
        if ev.feedback_type
        in {
            "correct_practice",
            "wrong_practice",
            "correct_provider_affiliation",
            "incorrect_provider_affiliation",
        }
    ]
    wrong_outcomes = sum(
        1
        for ev in identity_events
        if ev.feedback_type in {"wrong_practice", "incorrect_provider_affiliation"}
    )
    fp_rate = (wrong_outcomes / len(identity_events)) if identity_events else 0.0
    enough_for_threshold = len(events) >= 3 or len(unique_subjects) >= 2
    # Bounded safe adaptation of early-stop threshold within [78.0, 94.0]
    if enough_for_threshold and identity_events and fp_rate >= 0.20:
        thresholds["early_stop_identity"] = min(
            94.0, round(float(thresholds.get("early_stop_identity", 86.0)) + 2.0, 1)
        )
    elif enough_for_threshold and identity_events and fp_rate <= 0.05 and len(events) >= 8:
        thresholds["early_stop_identity"] = max(
            78.0, round(float(thresholds.get("early_stop_identity", 86.0)) - 1.0, 1)
        )

    total_existing = len(session.scalars(select(StrategyConfig)).all())
    idx = total_existing
    next_tag = f"strat-v3.{idx}-adaptive"
    while session.scalar(
        select(StrategyConfig.id).where(StrategyConfig.version_tag == next_tag)
    ):
        idx += 1
        next_tag = f"strat-v3.{idx}-adaptive"

    for row in session.scalars(
        select(StrategyConfig).where(StrategyConfig.is_active.is_(True))
    ).all():
        row.is_active = False

    avg_tokens = 0.0
    if runs:
        avg_tokens = round(
            sum((r.prompt_tokens or 0) + (r.completion_tokens or 0) for r in runs) / len(runs),
            1,
        )

    adapted = StrategyConfig(
        version_tag=next_tag,
        description=(
            f"Adaptive adjustment from {len(events)} unique feedback events and {len(runs)} runs "
            f"(FP identity rate {fp_rate:.1%})."
        ),
        source_priors=updated_priors,
        decision_thresholds=thresholds,
        is_active=True,
        is_baseline=False,
        parent_version_tag=current.version_tag,
        metrics_snapshot={
            "feedback_samples": len(events),
            "unique_subjects": len(unique_subjects),
            "fp_identity_rate": round(fp_rate, 4),
            "runs_evaluated": len(runs),
            "avg_tokens_per_run": avg_tokens,
        },
    )
    session.add(adapted)
    session.flush()
    return adapted
