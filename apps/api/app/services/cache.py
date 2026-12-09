import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models import (
    ResearchCacheEntry,
    ResearchEvidence,
    ResearchJob,
    ResearchSubject,
    VerificationHistory,
)

_SUBJECT_COLUMNS = {
    "practice": "practice_id",
    "location": "location_id",
    "provider": "provider_id",
    "employee": "employee_id",
    "contact": "contact_id",
    "website": "website_intelligence_id",
}


@dataclass(frozen=True)
class CacheLookup:
    entries: tuple[ResearchCacheEntry, ...]
    cache_hit: bool
    stale: bool
    job: ResearchJob | None
    job_reused: bool


def get_or_create_subject(
    session: Session, entity_type: str, entity_id: uuid.UUID
) -> ResearchSubject:
    column_name = _SUBJECT_COLUMNS.get(entity_type)
    if column_name is None:
        raise ValueError("Unsupported research entity type")
    column = getattr(ResearchSubject, column_name)
    existing = session.scalar(select(ResearchSubject).where(column == entity_id))
    if existing is not None:
        return existing
    subject = ResearchSubject(entity_type=entity_type, **{column_name: entity_id})
    session.add(subject)
    session.flush()
    return subject


def cache_ttl_days(settings: Settings, entity_type: str, cache_kind: str) -> int:
    if cache_kind == "raw_response":
        return settings.cache_raw_response_days
    if cache_kind == "contact_verification":
        return settings.cache_contact_verification_days
    if cache_kind == "website_technology" or entity_type == "website":
        return settings.cache_website_technology_days
    if entity_type == "provider":
        return settings.cache_npi_provider_days
    if entity_type == "practice":
        return settings.cache_practice_days
    if entity_type == "location":
        return settings.cache_facility_days
    if entity_type == "employee":
        return settings.cache_employee_days
    return settings.cache_practice_days


def lookup_cache(
    session: Session,
    settings: Settings,
    *,
    subject: ResearchSubject,
    source_id: uuid.UUID,
    cache_kind: str,
    source_cache_key: str = "default",
    force_refresh: bool = False,
    now: datetime | None = None,
) -> CacheLookup:
    current_time = now or datetime.now(UTC)
    entries = tuple(
        session.scalars(
            select(ResearchCacheEntry)
            .where(
                ResearchCacheEntry.subject_id == subject.id,
                ResearchCacheEntry.source_id == source_id,
                ResearchCacheEntry.cache_kind == cache_kind,
                ResearchCacheEntry.source_cache_key == source_cache_key,
            )
            .order_by(ResearchCacheEntry.last_collected_at.desc())
        )
    )
    latest = entries[0] if entries else None
    fresh = bool(
        latest
        and latest.expires_at
        and latest.expires_at > current_time
        and (latest.next_refresh_at is None or latest.next_refresh_at > current_time)
    )
    if fresh and not force_refresh:
        return CacheLookup(entries=entries, cache_hit=True, stale=False, job=None, job_reused=False)

    job, reused = get_or_create_research_job(
        session,
        subject_id=subject.id,
        source_id=source_id,
        cache_kind=cache_kind,
        source_cache_key=source_cache_key,
        force_refresh=force_refresh,
    )
    return CacheLookup(
        entries=entries,
        cache_hit=False,
        stale=bool(latest),
        job=job,
        job_reused=reused,
    )


def get_or_create_research_job(
    session: Session,
    *,
    subject_id: uuid.UUID,
    source_id: uuid.UUID,
    cache_kind: str,
    source_cache_key: str,
    force_refresh: bool,
) -> tuple[ResearchJob, bool]:
    raw_key = f"{subject_id}:{source_id}:{cache_kind}:{source_cache_key}"
    request_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    existing = session.scalar(select(ResearchJob).where(ResearchJob.active_key == request_key))
    if existing is not None:
        return existing, True

    job = ResearchJob(
        subject_id=subject_id,
        source_id=source_id,
        request_key=request_key,
        active_key=request_key,
        status="queued",
        force_refresh=force_refresh,
    )
    try:
        with session.begin_nested():
            session.add(job)
            session.flush()
    except IntegrityError:
        existing = session.scalar(select(ResearchJob).where(ResearchJob.active_key == request_key))
        if existing is None:
            raise
        return existing, True
    return job, False


def finish_research_job(
    session: Session, job: ResearchJob, *, succeeded: bool, error_code: str | None = None
) -> ResearchJob:
    now = datetime.now(UTC)
    job.status = "succeeded" if succeeded else "failed"
    job.finished_at = now
    job.last_error_code = error_code
    job.active_key = None
    session.flush()
    return job


def store_cache_payload(
    session: Session,
    settings: Settings,
    *,
    subject: ResearchSubject,
    source_id: uuid.UUID,
    cache_kind: str,
    payload: dict[str, object],
    source_cache_key: str = "default",
    source_record_id: str | None = None,
    source_url: str | None = None,
    confidence_score: float | None = None,
    verification_status: str = "unverified",
    collected_at: datetime | None = None,
) -> ResearchCacheEntry:
    collected = collected_at or datetime.now(UTC)
    canonical_payload = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    content_hash = hashlib.sha256(canonical_payload.encode("utf-8")).hexdigest()
    ttl = timedelta(days=cache_ttl_days(settings, subject.entity_type, cache_kind))
    entry = session.scalar(
        select(ResearchCacheEntry).where(
            ResearchCacheEntry.subject_id == subject.id,
            ResearchCacheEntry.source_id == source_id,
            ResearchCacheEntry.cache_kind == cache_kind,
            ResearchCacheEntry.source_cache_key == source_cache_key,
            ResearchCacheEntry.content_hash == content_hash,
        )
    )
    if entry is None:
        entry = ResearchCacheEntry(
            subject_id=subject.id,
            source_id=source_id,
            cache_kind=cache_kind,
            source_cache_key=source_cache_key,
            source_record_id=source_record_id,
            content_hash=content_hash,
            payload=payload,
            first_collected_at=collected,
            last_collected_at=collected,
            expires_at=collected + ttl,
            next_refresh_at=collected + ttl,
            confidence_score=confidence_score,
            verification_status=verification_status,
            collection_method="source",
        )
        session.add(entry)
        session.flush()
    else:
        entry.last_collected_at = collected
        entry.expires_at = collected + ttl
        entry.next_refresh_at = collected + ttl

    for field_name, observed_value in payload.items():
        if not isinstance(field_name, str):
            continue
        previous = session.scalar(
            select(ResearchEvidence)
            .where(
                ResearchEvidence.subject_id == subject.id,
                ResearchEvidence.field_name == field_name,
            )
            .order_by(ResearchEvidence.collected_at.desc())
            .limit(1)
        )
        evidence_exists = session.scalar(
            select(ResearchEvidence.id).where(
                ResearchEvidence.subject_id == subject.id,
                ResearchEvidence.field_name == field_name,
                ResearchEvidence.source_id == source_id,
                ResearchEvidence.content_hash == content_hash,
            )
        )
        if evidence_exists is None:
            session.add(
                ResearchEvidence(
                    subject_id=subject.id,
                    field_name=field_name,
                    observed_value=observed_value,
                    source_id=source_id,
                    source_url=source_url,
                    collected_at=collected,
                    confidence_score=confidence_score,
                    evidence_status=verification_status,
                    content_hash=content_hash,
                )
            )
        if previous is not None and previous.observed_value != observed_value:
            session.add(
                VerificationHistory(
                    subject_id=subject.id,
                    field_name=field_name,
                    previous_value=previous.observed_value,
                    new_value=observed_value,
                    verification_method="new_source_observation",
                    source_id=source_id,
                    changed_at=collected,
                    status="conflict",
                    reason="New observation differs from the latest stored evidence.",
                )
            )
    session.flush()
    return entry
