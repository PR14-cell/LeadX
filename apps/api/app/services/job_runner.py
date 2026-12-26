"""Background DiscoveryRun manager, intelligent verification queue, feedback loop, and KPIs."""

import asyncio
import contextlib
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings
from app.models.core import (
    Location,
    Practice,
    PracticeSpecialty,
    Provider,
    ProviderAffiliation,
    Specialty,
)
from app.models.research import (
    DiscoveryRun,
    DuplicateCandidate,
    LeadFeedbackEvent,
    ResearchEvidence,
    ResearchSource,
    ResearchSubject,
    VerificationHistory,
    VerificationQueueItem,
)
from app.schemas.research import AllSourceDiscoveryRequest
from app.services import (
    adaptive_planner,
    onsite_scraper,
    scoring_calibration,
    secrets_vault,
)
from app.services import discovery as discovery_service
from app.services import intelligence as intelligence_service
from app.services.normalization import normalize_domain, normalize_name, normalize_phone

logger = logging.getLogger(__name__)

QueueIssueCategory = Literal[
    "provider_affiliation_uncertain",
    "phone_role_unknown",
    "ownership_unclear",
    "shared_address_conflict",
    "specialty_or_location_conflict",
    "corporate_ownership_suspected",
    "outdated_contact",
]

VALID_FEEDBACK_TYPES: tuple[str, ...] = (
    "correct_practice",
    "wrong_practice",
    "correct_provider_affiliation",
    "incorrect_provider_affiliation",
    "correct_phone",
    "disconnected_phone",
    "shared_reception",
    "direct_office_line_confirmed",
    "independent_practice",
    "corporate_owned_practice",
    "decision_maker_identified",
    "interested",
    "not_interested",
    "follow_up_required",
    "converted_customer",
)

_ACTIVE_RUN_TASKS: dict[uuid.UUID, asyncio.Task[None]] = {}


def enqueue_verification_gaps_for_lead(
    session: Session,
    *,
    subject_id: uuid.UUID,
    lead_item: dict[str, Any],
) -> list[VerificationQueueItem]:
    """Identify the highest-value unresolved fields for a lead without scanning every source."""
    return intelligence_service.enqueue_verification_gaps_for_lead(
        session, subject_id=subject_id, lead_item=lead_item
    )


async def process_verification_queue_item(
    session: Session,
    *,
    item_id: uuid.UUID,
    settings: Settings,
    mark_unresolved_reason: str | None = None,
) -> VerificationQueueItem | None:
    """Execute the single highest-value next action on an unresolved verification queue item."""
    item = session.get(VerificationQueueItem, item_id)
    if not item:
        return None
    if item.status in {"resolved", "unresolved"} and not mark_unresolved_reason:
        return item

    item.status = "in_progress"
    item.attempts = int(item.attempts or 0) + 1
    session.flush()

    if mark_unresolved_reason:
        item.status = "unresolved"
        item.resolution_note = mark_unresolved_reason[:1000]
        item.resolved_at = datetime.now(UTC)
        session.flush()
        return item

    subject = session.get(ResearchSubject, item.subject_id)
    practice = (
        session.get(Practice, subject.practice_id) if subject and subject.practice_id else None
    )

    if practice and practice.website_url and item.field_name in {"phone_type", "ownership_type"}:
        try:
            onsite = await onsite_scraper.scrape_onsite_website(
                practice.website_url,
                timeout=4.0,
                cache_db_path=settings.discovery_cache_path,
                force_refresh=True,
            )
            if onsite.reachable and (onsite.phones or onsite.billing_coding_hiring):
                item.status = "resolved"
                item.resolution_note = (
                    f"Verified onsite website signals (phones={len(onsite.phones)}, "
                    f"title={onsite.page_title or 'ok'})."
                )
                item.resolved_at = datetime.now(UTC)
                session.flush()
                return item
        except Exception as exc:
            item.last_error = type(exc).__name__

    # If evidence remains insufficient, mark cleanly as unresolved with explicit explanation
    item.status = "unresolved"
    item.resolution_note = (
        "Sufficient corroborating evidence could not be confirmed from permitted "
        f"automated checks ({item.recommended_action or 'manual confirmation required'})."
    )
    item.resolved_at = datetime.now(UTC)
    session.flush()
    return item


def resolve_subject_for_lead_hint(
    session: Session,
    *,
    practice_name: str,
    npi: str | None = None,
    website_url: str | None = None,
    phone: str | None = None,
    create_if_missing: bool = False,
) -> ResearchSubject | None:
    """Resolve existing ResearchSubject for a discovered/saved lead via Practice identity hints."""
    norm_npi = (npi or "").strip()
    if norm_npi == "Unmatched":
        norm_npi = None
    norm_domain = normalize_domain(website_url)
    norm_phone = normalize_phone(phone)
    norm_name = normalize_name(practice_name) or practice_name.strip().lower()

    practice: Practice | None = None
    if norm_npi:
        ev_subj_id = session.scalar(
            select(ResearchEvidence.subject_id)
            .where(
                ResearchEvidence.field_name == "npi",
                ResearchEvidence.observed_value == norm_npi,
            )
            .limit(1)
        )
        if ev_subj_id is not None:
            subj = session.get(ResearchSubject, ev_subj_id)
            if subj is not None and subj.practice_id is not None:
                practice = session.get(Practice, subj.practice_id)
        if practice is None:
            practice = session.scalar(
                select(Practice)
                .join(ProviderAffiliation, ProviderAffiliation.practice_id == Practice.id)
                .join(Provider, Provider.id == ProviderAffiliation.provider_id)
                .where(Provider.npi == norm_npi)
                .limit(1)
            )
    if practice is None and norm_domain:
        practice = session.scalar(
            select(Practice).where(Practice.normalized_domain == norm_domain).limit(1)
        )
    if practice is None and norm_phone:
        practice = session.scalar(
            select(Practice)
            .where(Practice.normalized_name == norm_name, Practice.normalized_phone == norm_phone)
            .limit(1)
        )
    if practice is None and norm_name:
        practice = session.scalar(
            select(Practice).where(Practice.normalized_name == norm_name).limit(1)
        )
    if practice is not None:
        return intelligence_service.get_or_create_practice_subject(session, practice.id)

    if create_if_missing:
        _, subj = intelligence_service._find_or_upsert_practice(
            session,
            {
                "facility_name": practice_name,
                "npi": norm_npi or "Unmatched",
                "website_url": website_url,
                "phone": phone,
            },
            now=datetime.now(UTC),
        )
        return subj

    return None


def record_lead_feedback(
    session: Session,
    *,
    feedback_type: str,
    subject_id: uuid.UUID | None = None,
    practice_id: uuid.UUID | None = None,
    practice_name: str | None = None,
    npi: str | None = None,
    website_url: str | None = None,
    phone: str | None = None,
    outcome_value: str | None = None,
    notes: str | None = None,
    source_name: str | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> LeadFeedbackEvent:
    """Persist team feedback, update evidence history, source posteriors, and calibration."""
    if feedback_type not in VALID_FEEDBACK_TYPES:
        raise ValueError(f"Unsupported feedback_type '{feedback_type}'.")

    resolved_subject_id = subject_id
    practice: Practice | None = None
    if resolved_subject_id is None and practice_id is not None:
        practice = session.get(Practice, practice_id)
        if not practice:
            raise ValueError(f"Practice '{practice_id}' was not found.")
        subj = intelligence_service.get_or_create_practice_subject(session, practice.id)
        resolved_subject_id = subj.id
    elif resolved_subject_id is None and practice_name:
        subj = resolve_subject_for_lead_hint(
            session,
            practice_name=practice_name,
            npi=npi,
            website_url=website_url,
            phone=phone,
            create_if_missing=True,
        )
        if not subj:
            raise ValueError(f"Could not resolve Practice '{practice_name}'.")
        resolved_subject_id = subj.id
        if subj.practice_id:
            practice = session.get(Practice, subj.practice_id)
    elif resolved_subject_id is not None:
        subj = session.get(ResearchSubject, resolved_subject_id)
        if not subj:
            raise ValueError(f"ResearchSubject '{resolved_subject_id}' was not found.")
        if subj.practice_id:
            practice = session.get(Practice, subj.practice_id)
    else:
        raise ValueError("Either subject_id, practice_id, or practice_name must be provided.")

    strategy = adaptive_planner.ensure_active_strategy(session)
    _, _, scoring_ver = scoring_calibration.get_active_weights_and_version(session)
    now = datetime.now(UTC)

    ev = LeadFeedbackEvent(
        subject_id=resolved_subject_id,
        feedback_type=feedback_type,
        outcome_value=outcome_value,
        notes=notes,
        source_name=source_name,
        strategy_version_tag=strategy.version_tag,
        scoring_version=scoring_ver,
        actor_user_id=actor_user_id,
        created_at=now,
    )
    session.add(ev)

    # Apply direct factual evidence & verification transitions without fabricating claims
    team_source = intelligence_service.ensure_research_source(session, "Outreach Team Verification")
    if feedback_type == "direct_office_line_confirmed":
        intelligence_service.record_field_evidence_and_history(
            session,
            subject_id=resolved_subject_id,
            field_name="phone_type",
            value="verified_direct",
            source=team_source,
            confidence=0.98,
            status="verified",
            extraction_method="human_outreach_feedback",
            verification_method="human_outreach_feedback",
            evidence_reason=notes or "Team confirmed direct office line",
            actor_user_id=actor_user_id,
            now=now,
        )
        if practice:
            practice.contact_accuracy_confidence = max(
                float(practice.contact_accuracy_confidence or 0.0), 92.0
            )
    elif feedback_type == "disconnected_phone":
        intelligence_service.record_field_evidence_and_history(
            session,
            subject_id=resolved_subject_id,
            field_name="phone",
            value="disconnected",
            source=team_source,
            confidence=0.98,
            status="outdated",
            extraction_method="human_outreach_feedback",
            verification_method="human_outreach_feedback",
            evidence_reason=notes or "Team reported phone disconnected",
            actor_user_id=actor_user_id,
            now=now,
        )
        if practice:
            practice.contact_accuracy_confidence = 15.0
        session.add(
            VerificationQueueItem(
                subject_id=resolved_subject_id,
                field_name="phone",
                issue_category="outdated_contact",
                priority_score=90.0,
                expected_value=0.90,
                recommended_action="Search official website / Bing for active office line",
                status="pending",
            )
        )
    elif feedback_type == "shared_reception":
        intelligence_service.record_field_evidence_and_history(
            session,
            subject_id=resolved_subject_id,
            field_name="phone_type",
            value="shared_reception",
            source=team_source,
            confidence=0.95,
            status="verified",
            extraction_method="human_outreach_feedback",
            now=now,
        )
    elif feedback_type == "corporate_owned_practice":
        intelligence_service.record_field_evidence_and_history(
            session,
            subject_id=resolved_subject_id,
            field_name="ownership_type",
            value="corporate_chain",
            source=team_source,
            confidence=0.96,
            status="verified",
            extraction_method="human_outreach_feedback",
            now=now,
        )
        if practice:
            practice.ownership_type = "corporate_chain"
            practice.practice_independence_confidence = 10.0
    elif feedback_type == "independent_practice":
        intelligence_service.record_field_evidence_and_history(
            session,
            subject_id=resolved_subject_id,
            field_name="ownership_type",
            value="independent_confirmed",
            source=team_source,
            confidence=0.96,
            status="verified",
            extraction_method="human_outreach_feedback",
            now=now,
        )
        if practice:
            practice.practice_independence_confidence = max(
                float(practice.practice_independence_confidence or 0.0), 90.0
            )
    elif feedback_type in {"wrong_practice", "incorrect_provider_affiliation"}:
        if practice:
            practice.identity_confidence = min(float(practice.identity_confidence or 50.0), 25.0)
            practice.verification_status = "conflicting"
        intelligence_service.record_field_evidence_and_history(
            session,
            subject_id=resolved_subject_id,
            field_name="identity",
            value=feedback_type,
            source=team_source,
            confidence=0.96,
            status="conflicting",
            extraction_method="human_outreach_feedback",
            verification_method="human_outreach_feedback",
            evidence_reason=notes,
            actor_user_id=actor_user_id,
            now=now,
        )

    # Update bandit source reliability posterior using the matching domain's evidence source
    target_src = source_name
    if not target_src:
        preferred_fields: tuple[str, ...]
        if feedback_type in {
            "correct_phone",
            "direct_office_line_confirmed",
            "disconnected_phone",
            "shared_reception",
        }:
            preferred_fields = ("phone", "phone_type")
        elif feedback_type in {"independent_practice", "corporate_owned_practice"}:
            preferred_fields = ("ownership_type", "facility_name", "npi")
        else:
            preferred_fields = ("npi", "facility_name", "provider_name")

        ev_rows = session.execute(
            select(ResearchEvidence, ResearchSource.name)
            .join(ResearchSource, ResearchSource.id == ResearchEvidence.source_id)
            .where(
                ResearchEvidence.subject_id == resolved_subject_id,
                ResearchSource.name.notin_(
                    ("Outreach Team Verification", "System Verification Queue")
                ),
            )
            .order_by(ResearchEvidence.collected_at.desc())
        ).all()
        matched_src_name = next(
            (s_name for ev_row, s_name in ev_rows if ev_row.field_name in preferred_fields),
            None,
        )
        if not matched_src_name and ev_rows:
            matched_src_name = ev_rows[0][1]
        target_src = matched_src_name

    # Prevent repeated duplicate submissions on the same lead from distorting source posteriors
    session.flush()
    prior_dup_exists = session.scalar(
        select(LeadFeedbackEvent.id)
        .where(
            LeadFeedbackEvent.subject_id == resolved_subject_id,
            LeadFeedbackEvent.feedback_type == feedback_type,
            LeadFeedbackEvent.id != ev.id,
        )
        .limit(1)
    )

    if target_src and not prior_dup_exists:
        positive_src_signals = {
            "correct_practice",
            "correct_provider_affiliation",
            "correct_phone",
            "direct_office_line_confirmed",
            "independent_practice",
            "converted_customer",
        }
        negative_src_signals = {
            "wrong_practice",
            "incorrect_provider_affiliation",
            "disconnected_phone",
        }
        if feedback_type in positive_src_signals:
            adaptive_planner.record_source_observation(
                session, source_name=target_src, verified_useful=True
            )
        elif feedback_type in negative_src_signals:
            adaptive_planner.record_source_observation(
                session, source_name=target_src, verified_useful=False
            )

    # Trigger calibration / adaptation every 5 feedback events automatically
    total_events = int(
        session.scalar(select(func.count()).select_from(LeadFeedbackEvent)) or 0
    )
    if total_events >= 5 and total_events % 5 == 0:
        adaptive_planner.evaluate_and_adapt_strategy(session, min_feedback_samples=5)
        scoring_calibration.calibrate_scoring_weights(session, min_feedback_samples=5)

    session.flush()
    return ev


def create_and_launch_discovery_run(
    session: Session,
    *,
    session_factory: sessionmaker[Session] | None,
    request: AllSourceDiscoveryRequest,
    settings: Settings,
    actor_user_id: uuid.UUID | None,
) -> DiscoveryRun:
    """Create a persistent DiscoveryRun record and dispatch it as a cancellable async task."""
    strategy = adaptive_planner.ensure_active_strategy(session)
    cats = ", ".join(request.categories or [request.category])
    locs = ", ".join(request.states or [request.state])
    query_summary = f"{cats} in {locs}, {request.country}"

    sanitized_payload = request.model_dump(mode="json", exclude={"api_overrides"})
    # Return any identical queued/running DiscoveryRun rather than launching duplicate jobs
    active_runs = session.scalars(
        select(DiscoveryRun)
        .where(DiscoveryRun.status.in_(("queued", "running")))
        .order_by(DiscoveryRun.created_at.desc())
    ).all()
    for active in active_runs:
        if active.request_payload == sanitized_payload:
            return active
    run = DiscoveryRun(
        query_summary=query_summary[:255],
        request_payload=sanitized_payload,
        status="queued",
        strategy_version_tag=strategy.version_tag,
        cursor_state={"stage": "queued"},
        requested_by_user_id=actor_user_id,
    )
    session.add(run)
    session.commit()
    session.refresh(run)
    run_id_val = run.id

    if session_factory is not None:
        task = asyncio.create_task(
            _execute_background_run(
                run_id_val,
                session_factory=session_factory,
                request=request,
                settings=settings,
                actor_user_id=actor_user_id,
            )
        )
        _ACTIVE_RUN_TASKS[run_id_val] = task

        def _cleanup_created(t: asyncio.Task, rid: uuid.UUID = run_id_val) -> None:
            if _ACTIVE_RUN_TASKS.get(rid) is t:
                _ACTIVE_RUN_TASKS.pop(rid, None)

        task.add_done_callback(_cleanup_created)

    return run


async def _execute_background_run(
    run_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session],
    request: AllSourceDiscoveryRequest,
    settings: Settings,
    actor_user_id: uuid.UUID | None,
) -> None:
    t0 = time.perf_counter()
    with session_factory() as db:
        run = db.get(DiscoveryRun, run_id)
        if not run or run.status in {"cancelled", "paused"}:
            return
        # Pre-seed adaptive defaults here so discover_all_sources stays read-only until persistence
        adaptive_planner.ensure_active_strategy(db)
        scoring_calibration.ensure_active_scoring_version(db)
        run.status = "running"
        run.started_at = datetime.now(UTC)
        run.cursor_state = {"stage": "running"}
        db.commit()

    async def _on_progress(event: dict[str, Any]) -> None:
        try:
            with session_factory() as db:
                run = db.get(DiscoveryRun, run_id)
                if not run:
                    return
                if run.status in {"cancelled", "paused"}:
                    raise asyncio.CancelledError("DiscoveryRun stopped by operator")
                merged_cursor = dict(run.cursor_state or {})
                if event.get("stage") == "complete":
                    merged_cursor["stage"] = "finalizing"
                else:
                    for key, value in event.items():
                        if key != "response":
                            merged_cursor[key] = value
                run.cursor_state = merged_cursor
                db.commit()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.debug("Skipped transient progress cursor update for run %s", run_id)

    try:
        with session_factory() as db:
            result = await discovery_service.discover_all_sources(
                request,
                settings=settings,
                on_progress=_on_progress,
                db_session=db,
                actor_user_id=actor_user_id,
            )
            run = db.get(DiscoveryRun, run_id)
            if run and run.status not in {"cancelled", "paused"}:
                usage = result.token_usage or {}
                run.status = "succeeded"
                run.finished_at = datetime.now(UTC)
                run.duration_ms = max(1, int((time.perf_counter() - t0) * 1000))
                run.strategy_version_tag = result.strategy_version_tag or run.strategy_version_tag
                run.prompt_tokens = int(usage.get("prompt_tokens") or 0)
                run.completion_tokens = int(usage.get("completion_tokens") or 0)
                run.estimated_cost_usd = float(usage.get("estimated_cost_usd") or 0.0)
                run.source_calls = int(usage.get("source_calls") or 0)
                run.cache_hits = int(usage.get("cache_hits") or 0)
                run.leads_found = result.total_count
                run.duplicates_removed = result.duplicates_removed
                run.verified_independent_count = sum(
                    1
                    for item in result.items
                    if (item.identity_confidence or 0.0) >= 75.0
                    and (item.practice_independence_confidence or 0.0) >= 70.0
                )
                run.high_priority_rcm_count = sum(
                    1
                    for item in result.items
                    if (item.rcm_opportunity_score or 0.0) >= 70.0
                    and (item.identity_confidence or 0.0) >= 50.0
                )
                merged_final_cursor = dict(run.cursor_state or {})
                merged_final_cursor.pop("partial_leads", None)
                merged_final_cursor.update(
                    {
                        "stage": "completed",
                        "history_id": result.history_id,
                        "emails_found": result.emails_found,
                        "duplicates_removed": result.duplicates_removed,
                    }
                )
                run.cursor_state = merged_final_cursor
                run.result_summary = {
                    "history_id": result.history_id,
                    "query_summary": result.query_summary,
                    "source_mode": result.source_mode,
                    "emails_found": result.emails_found,
                    "ai_model_used": result.ai_model_used,
                    "from_cache": result.from_cache,
                    "cached_at": result.cached_at,
                    "warnings": list(result.warnings or []),
                    "token_usage": usage,
                }
            db.commit()
    except asyncio.CancelledError:
        with session_factory() as db:
            run = db.get(DiscoveryRun, run_id)
            if run and run.status == "running":
                run.status = "cancelled"
                run.finished_at = datetime.now(UTC)
                db.commit()
    except Exception as exc:
        eff = secrets_vault.resolve_effective_secrets(settings)
        safe_err = secrets_vault.sanitize_error_message(
            str(exc) or type(exc).__name__,
            eff.google_maps_api_key,
            eff.gemini_api_key,
            eff.openai_api_key,
            eff.cms_npi_api_key,
        )
        with session_factory() as db:
            run = db.get(DiscoveryRun, run_id)
            if run and run.status == "running":
                run.status = "failed"
                run.error_message = safe_err[:1000]
                run.finished_at = datetime.now(UTC)
                run.duration_ms = max(1, int((time.perf_counter() - t0) * 1000))
                db.commit()


def control_discovery_run(
    session: Session,
    *,
    run_id: uuid.UUID,
    action: Literal["pause", "cancel", "resume", "retry"],
    session_factory: sessionmaker[Session] | None = None,
    settings: Settings | None = None,
    actor_user_id: uuid.UUID | None = None,
) -> DiscoveryRun | None:
    """Pause, cancel, resume, or retry a persisted DiscoveryRun cleanly."""
    run = session.get(DiscoveryRun, run_id)
    if not run:
        return None

    if action in {"pause", "cancel"}:
        if run.status in {"succeeded", "failed"}:
            raise ValueError(f"Cannot {action} a discovery run with status '{run.status}'.")
        if action == "pause" and run.status == "cancelled":
            raise ValueError("Cannot pause a cancelled discovery run.")
        run.status = "paused" if action == "pause" else "cancelled"
        run.finished_at = datetime.now(UTC) if action == "cancel" else None
        task = _ACTIVE_RUN_TASKS.get(run_id)
        if task and not task.done():
            task.cancel()
        session.commit()
        session.refresh(run)
        return run

    if action == "resume" and run.status not in {"paused", "failed", "cancelled"}:
        raise ValueError(f"Cannot resume a discovery run with status '{run.status}'.")
    if action == "retry" and run.status in {"running", "queued"}:
        raise ValueError("Discovery run is already active.")

    validated_req: AllSourceDiscoveryRequest | None = None
    if session_factory is not None and settings is not None:
        validated_req = AllSourceDiscoveryRequest(**(run.request_payload or {}))

    # Resume or retry
    run.status = "queued"
    run.error_message = None
    run.finished_at = None
    session.commit()
    session.refresh(run)
    run_id_val = run.id

    if session_factory is not None and settings is not None and validated_req is not None:
        task = asyncio.create_task(
            _execute_background_run(
                run_id_val,
                session_factory=session_factory,
                request=validated_req,
                settings=settings,
                actor_user_id=actor_user_id or run.requested_by_user_id,
            )
        )
        _ACTIVE_RUN_TASKS[run_id_val] = task

        def _cleanup_resumed(t: asyncio.Task, rid: uuid.UUID = run_id_val) -> None:
            if _ACTIVE_RUN_TASKS.get(rid) is t:
                _ACTIVE_RUN_TASKS.pop(rid, None)

        task.add_done_callback(_cleanup_resumed)
    return run


def build_intelligence_telemetry(session: Session) -> dict[str, Any]:
    """Build complete Section 10 dashboard telemetry from live DB state."""
    total_practices = int(session.scalar(select(func.count()).select_from(Practice)) or 0)
    verified_indep = int(
        session.scalar(
            select(func.count())
            .select_from(Practice)
            .where(
                Practice.identity_confidence >= 70.0,
                Practice.practice_independence_confidence >= 65.0,
            )
        )
        or 0
    )
    high_priority_rcm = int(
        session.scalar(
            select(func.count())
            .select_from(Practice)
            .where(
                Practice.rcm_opportunity_score >= 70.0,
                Practice.identity_confidence >= 50.0,
            )
        )
        or 0
    )

    ev_total = int(session.scalar(select(func.count()).select_from(ResearchEvidence)) or 0)
    ev_verified = int(
        session.scalar(
            select(func.count())
            .select_from(ResearchEvidence)
            .where(ResearchEvidence.evidence_status.in_(("verified", "strongly_supported")))
        )
        or 0
    )
    verif_rate = round(ev_verified / ev_total, 4) if ev_total > 0 else 0.0

    dupe_count = int(session.scalar(select(func.count()).select_from(DuplicateCandidate)) or 0)
    duplicate_rate = (
        round(dupe_count / max(1, total_practices + dupe_count), 4) if total_practices else 0.0
    )

    events = session.scalars(select(LeadFeedbackEvent)).all()
    feedback_counts: dict[str, int] = {}
    deduped_events: list[LeadFeedbackEvent] = []
    seen_fb_pairs: set[tuple[uuid.UUID, str]] = set()
    for ev in events:
        feedback_counts[ev.feedback_type] = feedback_counts.get(ev.feedback_type, 0) + 1
        key = (ev.subject_id, ev.feedback_type)
        if key not in seen_fb_pairs:
            seen_fb_pairs.add(key)
            deduped_events.append(ev)
    fp_types = {"wrong_practice", "incorrect_provider_affiliation", "corporate_owned_practice"}
    identity_corp_types = fp_types | {
        "correct_practice",
        "correct_provider_affiliation",
        "independent_practice",
    }
    fp_events = sum(1 for ev in deduped_events if ev.feedback_type in fp_types)
    fp_denom = sum(1 for ev in deduped_events if ev.feedback_type in identity_corp_types)
    false_positive_rate = round(fp_events / fp_denom, 4) if fp_denom > 0 else 0.0

    sources = session.scalars(select(ResearchSource)).all()
    source_rows: list[dict[str, Any]] = []
    for src in sources:
        a = float(src.alpha_success or 4.0)
        b = float(src.beta_failure or 1.0)
        source_rows.append(
            {
                "name": src.name,
                "reliability": round(a / max(1.0, a + b), 3),
                "alpha_success": round(a, 2),
                "beta_failure": round(b, 2),
                "avg_latency_ms": round(float(src.avg_latency_ms or 0.0), 1),
                "avg_cost_usd": round(float(src.avg_cost_usd or 0.0), 5),
                "health_status": src.health_status,
            }
        )
    source_rows.sort(key=lambda r: r["reliability"], reverse=True)

    awaiting_verif = int(
        session.scalar(
            select(func.count())
            .select_from(VerificationQueueItem)
            .where(VerificationQueueItem.status.in_(("pending", "in_progress")))
        )
        or 0
    )

    runs = session.scalars(select(DiscoveryRun)).all()
    total_prompt = sum(int(r.prompt_tokens or 0) for r in runs)
    total_comp = sum(int(r.completion_tokens or 0) for r in runs)
    total_cost = round(sum(float(r.estimated_cost_usd or 0.0) for r in runs), 5)
    total_duration = sum(int(r.duration_ms or 0) for r in runs)
    total_qualified = sum(int(r.verified_independent_count or 0) for r in runs)
    avg_time_ms = round(total_duration / max(1, total_qualified), 1) if total_qualified else 0.0

    # Lead quality grouped by specialty and geography (top 8 buckets)
    spec_rows = session.execute(
        select(
            Specialty.canonical_name,
            func.count(Practice.id),
            func.avg(Practice.rcm_opportunity_score),
            func.avg(Practice.identity_confidence),
        )
        .join(PracticeSpecialty, PracticeSpecialty.specialty_id == Specialty.id)
        .join(Practice, Practice.id == PracticeSpecialty.practice_id)
        .group_by(Specialty.canonical_name)
        .limit(8)
    ).all()
    by_specialty = [
        {
            "specialty": name,
            "count": int(cnt),
            "avg_rcm_score": round(float(avg_r or 0.0), 1),
            "avg_identity_confidence": round(float(avg_id or 0.0), 1),
        }
        for name, cnt, avg_r, avg_id in spec_rows
    ]

    geo_rows = session.execute(
        select(
            Location.state,
            func.count(Practice.id),
            func.avg(Practice.rcm_opportunity_score),
        )
        .join(Practice, Practice.id == Location.practice_id)
        .where(Location.state.is_not(None))
        .group_by(Location.state)
        .limit(8)
    ).all()
    by_geography = [
        {"state": st, "count": int(cnt), "avg_rcm_score": round(float(avg_r or 0.0), 1)}
        for st, cnt, avg_r in geo_rows
    ]

    active_strategy = adaptive_planner.ensure_active_strategy(session)
    _, gate_threshold, active_scoring_tag = scoring_calibration.get_active_weights_and_version(
        session
    )

    return {
        "total_discovered_practices": total_practices,
        "verified_independent_practices": verified_indep,
        "high_priority_rcm_opportunities": high_priority_rcm,
        "verification_success_rate": verif_rate,
        "duplicate_rate": duplicate_rate,
        "false_positive_rate": false_positive_rate,
        "source_reliability": source_rows,
        "leads_awaiting_verification": awaiting_verif,
        "discovery_cost_usd": total_cost,
        "ai_token_usage": {
            "prompt_tokens": total_prompt,
            "completion_tokens": total_comp,
            "total_tokens": total_prompt + total_comp,
            "runs_count": len(runs),
        },
        "average_time_per_qualified_lead_ms": avg_time_ms,
        "lead_quality_by_specialty": by_specialty,
        "lead_quality_by_geography": by_geography,
        "lead_quality_by_source": source_rows,
        "conversion_feedback": {
            "total_events": len(events),
            "interested": feedback_counts.get("interested", 0),
            "converted_customer": feedback_counts.get("converted_customer", 0),
            "by_type": feedback_counts,
        },
        "active_strategy_version": active_strategy.version_tag,
        "active_scoring_version": active_scoring_tag,
        "identity_gate_threshold": gate_threshold,
    }


def get_subject_evidence_timeline(
    session: Session, *, practice_id: uuid.UUID | None = None, subject_id: uuid.UUID | None = None
) -> dict[str, Any] | None:
    """Return full field evidence timeline, verification history, queue gaps, and feedback."""
    subj: ResearchSubject | None = None
    if subject_id is not None:
        subj = session.get(ResearchSubject, subject_id)
    elif practice_id is not None:
        subj = session.scalar(
            select(ResearchSubject).where(ResearchSubject.practice_id == practice_id)
        )
    if not subj:
        return None

    practice = session.get(Practice, subj.practice_id) if subj.practice_id else None
    ev_rows = session.scalars(
        select(ResearchEvidence)
        .where(ResearchEvidence.subject_id == subj.id)
        .order_by(ResearchEvidence.collected_at.desc())
    ).all()
    hist_rows = session.scalars(
        select(VerificationHistory)
        .where(VerificationHistory.subject_id == subj.id)
        .order_by(VerificationHistory.changed_at.desc())
    ).all()
    q_rows = session.scalars(
        select(VerificationQueueItem)
        .where(VerificationQueueItem.subject_id == subj.id)
        .order_by(VerificationQueueItem.priority_score.desc())
    ).all()
    fb_rows = session.scalars(
        select(LeadFeedbackEvent)
        .where(LeadFeedbackEvent.subject_id == subj.id)
        .order_by(LeadFeedbackEvent.created_at.desc())
    ).all()

    source_names = {
        s.id: s.name for s in session.scalars(select(ResearchSource)).all()
    }
    return {
        "subject_id": str(subj.id),
        "practice_id": str(practice.id) if practice else None,
        "practice_name": practice.practice_name if practice else None,
        "scores": (
            {
                "identity_confidence": practice.identity_confidence,
                "business_existence_confidence": practice.business_existence_confidence,
                "contact_accuracy_confidence": practice.contact_accuracy_confidence,
                "practice_independence_confidence": practice.practice_independence_confidence,
                "rcm_opportunity_score": practice.rcm_opportunity_score,
                "scoring_version": practice.scoring_version,
            }
            if practice
            else None
        ),
        "field_evidence": [
            {
                "id": str(e.id),
                "field_name": e.field_name,
                "observed_value": e.observed_value,
                "source": source_names.get(e.source_id),
                "source_url": e.source_url,
                "evidence_status": e.evidence_status,
                "confidence": e.confidence_score,
                "extraction_method": e.extraction_method,
                "first_observed_at": (
                    e.first_observed_at.isoformat() if e.first_observed_at else None
                ),
                "collected_at": e.collected_at.isoformat() if e.collected_at else None,
                "conflicting_values": e.conflicting_values or [],
            }
            for e in ev_rows
        ],
        "verification_history": [
            {
                "id": str(h.id),
                "field_name": h.field_name,
                "previous_value": h.previous_value,
                "new_value": h.new_value,
                "verification_method": h.verification_method,
                "status": h.status,
                "reason": h.reason,
                "changed_at": h.changed_at.isoformat() if h.changed_at else None,
            }
            for h in hist_rows
        ],
        "verification_queue": [
            {
                "id": str(q.id),
                "field_name": q.field_name,
                "issue_category": q.issue_category,
                "priority_score": q.priority_score,
                "recommended_action": q.recommended_action,
                "status": q.status,
                "resolution_note": q.resolution_note,
            }
            for q in q_rows
        ],
        "feedback_events": [
            {
                "id": str(f.id),
                "feedback_type": f.feedback_type,
                "notes": f.notes,
                "source_name": f.source_name,
                "created_at": f.created_at.isoformat() if f.created_at else None,
            }
            for f in fb_rows
        ],
    }


def recover_orphaned_discovery_runs(session: Session) -> int:
    """Mark interrupted running/queued DiscoveryRuns paused on startup so they stay resumable."""
    from app.models.research import ResearchJob

    now = datetime.now(UTC)
    recovered = 0
    orphaned_runs = session.scalars(
        select(DiscoveryRun).where(DiscoveryRun.status.in_(("running", "queued")))
    ).all()
    for run in orphaned_runs:
        task = _ACTIVE_RUN_TASKS.get(run.id)
        if task is None or task.done():
            run.status = "paused"
            run.error_message = (
                run.error_message
                or "Interrupted by server restart; ready to resume."
            )
            recovered += 1

    orphaned_jobs = session.scalars(
        select(ResearchJob).where(ResearchJob.status.in_(("running", "queued")))
    ).all()
    for job in orphaned_jobs:
        job.status = "failed"
        job.last_error_code = job.last_error_code or "interrupted_restart"
        job.active_key = None
        job.finished_at = job.finished_at or now
        recovered += 1

    if recovered:
        session.flush()
    return recovered


def shutdown_background_tasks() -> None:
    """Cancel any active in-process DiscoveryRun tasks cleanly on shutdown."""
    for task in list(_ACTIVE_RUN_TASKS.values()):
        if not task.done():
            with contextlib.suppress(Exception):
                task.cancel()


async def shutdown_background_tasks_async(timeout_sec: float = 5.0) -> None:
    """Cancel and await active background tasks so DB sessions close before engine.dispose()."""
    active = [t for t in list(_ACTIVE_RUN_TASKS.values()) if not t.done()]
    for task in active:
        with contextlib.suppress(Exception):
            task.cancel()
    if active:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(
                asyncio.gather(*active, return_exceptions=True),
                timeout=timeout_sec,
            )
