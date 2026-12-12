import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin, UTCDateTime, UUIDPrimaryKeyMixin


class ResearchSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "research_sources"
    __table_args__ = (
        CheckConstraint("requests_per_minute IS NULL OR requests_per_minute > 0"),
        CheckConstraint("max_concurrency IS NULL OR max_concurrency > 0"),
        CheckConstraint("request_timeout_seconds > 0"),
        CheckConstraint("max_response_bytes > 0"),
        CheckConstraint("reliability_weight >= 0 AND reliability_weight <= 1"),
        CheckConstraint("alpha_success > 0 AND beta_failure > 0"),
        CheckConstraint("stale_after_days > 0"),
        Index("ix_research_sources_status", "enabled", "health_status"),
    )

    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    source_type: Mapped[str] = mapped_column(String(60), nullable=False)
    base_domain: Mapped[str] = mapped_column(String(253), nullable=False, index=True)
    source_category: Mapped[str] = mapped_column(String(80), nullable=False)
    access_method: Mapped[str] = mapped_column(String(60), nullable=False)
    terms_reference: Mapped[str | None] = mapped_column(String(2048))
    requests_per_minute: Mapped[int | None]
    max_concurrency: Mapped[int | None]
    request_timeout_seconds: Mapped[int] = mapped_column(nullable=False, default=10)
    max_response_bytes: Mapped[int] = mapped_column(nullable=False, default=2_000_000)
    enabled: Mapped[bool] = mapped_column(nullable=False, default=False)
    health_status: Mapped[str] = mapped_column(String(30), nullable=False, default="unknown")
    reliability_weight: Mapped[float] = mapped_column(Float, nullable=False, default=0.7)
    alpha_success: Mapped[float] = mapped_column(Float, nullable=False, default=4.0)
    beta_failure: Mapped[float] = mapped_column(Float, nullable=False, default=1.0)
    avg_latency_ms: Mapped[float | None] = mapped_column(Float)
    avg_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    stale_after_days: Mapped[int] = mapped_column(nullable=False, default=14)
    last_success_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_failure_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_failure_code: Mapped[str | None] = mapped_column(String(80))
    etag: Mapped[str | None] = mapped_column(String(500))
    last_modified: Mapped[str | None] = mapped_column(String(500))


class ResearchSubject(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "research_subjects"
    __table_args__ = (
        CheckConstraint(
            "(entity_type = 'practice' AND practice_id IS NOT NULL AND location_id IS NULL "
            "AND provider_id IS NULL AND employee_id IS NULL AND contact_id IS NULL "
            "AND website_intelligence_id IS NULL) OR "
            "(entity_type = 'location' AND practice_id IS NULL AND location_id IS NOT NULL "
            "AND provider_id IS NULL AND employee_id IS NULL AND contact_id IS NULL "
            "AND website_intelligence_id IS NULL) OR "
            "(entity_type = 'provider' AND practice_id IS NULL AND location_id IS NULL "
            "AND provider_id IS NOT NULL AND employee_id IS NULL AND contact_id IS NULL "
            "AND website_intelligence_id IS NULL) OR "
            "(entity_type = 'employee' AND practice_id IS NULL AND location_id IS NULL "
            "AND provider_id IS NULL AND employee_id IS NOT NULL AND contact_id IS NULL "
            "AND website_intelligence_id IS NULL) OR "
            "(entity_type = 'contact' AND practice_id IS NULL AND location_id IS NULL "
            "AND provider_id IS NULL AND employee_id IS NULL AND contact_id IS NOT NULL "
            "AND website_intelligence_id IS NULL) OR "
            "(entity_type = 'website' AND practice_id IS NULL AND location_id IS NULL "
            "AND provider_id IS NULL AND employee_id IS NULL AND contact_id IS NULL "
            "AND website_intelligence_id IS NOT NULL)",
            name="ck_research_subject_exactly_one_entity",
        ),
        Index("ix_research_subject_type", "entity_type"),
    )

    entity_type: Mapped[str] = mapped_column(String(30), nullable=False)
    practice_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practices.id", ondelete="RESTRICT"), unique=True
    )
    location_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practice_locations.id", ondelete="RESTRICT"), unique=True
    )
    provider_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("providers.id", ondelete="RESTRICT"), unique=True
    )
    employee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("practice_employees.id", ondelete="RESTRICT"), unique=True
    )
    contact_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("business_contacts.id", ondelete="RESTRICT"), unique=True
    )
    website_intelligence_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("website_intelligence.id", ondelete="RESTRICT"), unique=True
    )


class ResearchEvidence(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "research_evidence"
    __table_args__ = (
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)"
        ),
        Index("ix_research_evidence_subject_field", "subject_id", "field_name"),
        Index("ix_research_evidence_source", "source_id", "collected_at"),
    )

    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(160), nullable=False)
    observed_value: Mapped[Any] = mapped_column(JSON, nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_sources.id", ondelete="RESTRICT"), nullable=False
    )
    source_url: Mapped[str | None] = mapped_column(String(2048))
    first_observed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    collected_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    confidence_score: Mapped[float | None] = mapped_column(Float)
    evidence_status: Mapped[str] = mapped_column(String(30), nullable=False, default="unverified")
    extraction_method: Mapped[str | None] = mapped_column(String(60))
    conflicting_values: Mapped[list[Any] | None] = mapped_column(JSON)
    content_hash: Mapped[str | None] = mapped_column(String(64))


class VerificationHistory(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "verification_history"
    __table_args__ = (Index("ix_verification_history_subject_time", "subject_id", "changed_at"),)

    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(160), nullable=False)
    previous_value: Mapped[Any | None] = mapped_column(JSON)
    new_value: Mapped[Any | None] = mapped_column(JSON)
    verification_method: Mapped[str] = mapped_column(String(80), nullable=False)
    source_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("research_sources.id"))
    changed_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_users.id"))


class ResearchCacheEntry(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "research_cache_entries"
    __table_args__ = (
        UniqueConstraint(
            "subject_id", "source_id", "cache_kind", "source_cache_key", "content_hash"
        ),
        CheckConstraint(
            "confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1)"
        ),
        Index("ix_research_cache_freshness", "subject_id", "next_refresh_at", "expires_at"),
    )

    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_sources.id", ondelete="RESTRICT"), nullable=False
    )
    cache_kind: Mapped[str] = mapped_column(String(80), nullable=False)
    source_cache_key: Mapped[str] = mapped_column(String(300), nullable=False, default="default")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    source_record_id: Mapped[str | None] = mapped_column(String(300))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    first_collected_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_collected_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    last_verified_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    next_refresh_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    confidence_score: Mapped[float | None] = mapped_column(Float)
    verification_status: Mapped[str] = mapped_column(
        String(30), nullable=False, default="unverified"
    )
    collection_method: Mapped[str] = mapped_column(String(20), nullable=False, default="source")


class ResearchJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "research_jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')"),
        Index(
            "uq_research_jobs_active_key",
            "active_key",
            unique=True,
            postgresql_where=text("active_key IS NOT NULL"),
            sqlite_where=text("active_key IS NOT NULL"),
        ),
        Index("ix_research_jobs_subject_status", "subject_id", "status"),
    )

    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_sources.id", ondelete="RESTRICT"), nullable=False
    )
    request_key: Mapped[str] = mapped_column(String(64), nullable=False)
    active_key: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    force_refresh: Mapped[bool] = mapped_column(nullable=False, default=False)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_users.id"))
    attempt_count: Mapped[int] = mapped_column(nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_error_code: Mapped[str | None] = mapped_column(String(80))


class DuplicateCandidate(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "duplicate_candidates"
    __table_args__ = (
        CheckConstraint("subject_a_id <> subject_b_id"),
        CheckConstraint("confidence_score >= 0 AND confidence_score <= 1"),
        UniqueConstraint("subject_a_id", "subject_b_id"),
        Index("ix_duplicate_candidates_status", "review_status", "confidence_score"),
    )

    subject_a_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    subject_b_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    match_reasons: Mapped[list[dict[str, Any]]] = mapped_column(JSON, nullable=False)
    confidence_score: Mapped[float] = mapped_column(Float, nullable=False)
    review_status: Mapped[str] = mapped_column(String(30), nullable=False, default="pending")
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    review_note: Mapped[str | None] = mapped_column(Text)


class ResearchHistory(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "research_history"
    __table_args__ = (Index("ix_research_history_user_time", "user_id", "searched_at"),)

    query_text: Mapped[str] = mapped_column(String(500), nullable=False)
    normalized_query: Mapped[str] = mapped_column(String(500), nullable=False)
    filters: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_users.id"))
    searched_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    records_found: Mapped[int] = mapped_column(nullable=False, default=0)
    cache_hits: Mapped[int] = mapped_column(nullable=False, default=0)
    source_requests: Mapped[int] = mapped_column(nullable=False, default=0)
    research_status: Mapped[str] = mapped_column(String(30), nullable=False, default="completed")
    duration_ms: Mapped[int | None] = mapped_column()


class DataQualityIssue(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "data_quality_issues"
    __table_args__ = (Index("ix_data_quality_subject_status", "subject_id", "status"),)

    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    field_name: Mapped[str | None] = mapped_column(String(160))
    issue_type: Mapped[str] = mapped_column(String(60), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="open")
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    detected_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class StrategyConfig(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "strategy_configs"
    __table_args__ = (Index("ix_strategy_configs_active", "is_active"),)

    version_tag: Mapped[str] = mapped_column(String(60), nullable=False, unique=True)
    description: Mapped[str | None] = mapped_column(Text)
    source_priors: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    decision_thresholds: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_baseline: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    parent_version_tag: Mapped[str | None] = mapped_column(String(60))
    metrics_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_users.id"))


class ScoringWeightVersion(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "scoring_weight_versions"
    __table_args__ = (Index("ix_scoring_weight_versions_active", "is_active"),)

    version_tag: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    weights: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    identity_gate_threshold: Mapped[float] = mapped_column(Float, nullable=False, default=45.0)
    calibration_notes: Mapped[str | None] = mapped_column(Text)
    evaluation_metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class DiscoveryRun(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "discovery_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'paused', 'succeeded', 'failed', 'cancelled')"
        ),
        Index("ix_discovery_runs_status_time", "status", "created_at"),
    )

    query_summary: Mapped[str] = mapped_column(String(500), nullable=False)
    request_payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    strategy_version_tag: Mapped[str | None] = mapped_column(String(60))
    cursor_state: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    prompt_tokens: Mapped[int] = mapped_column(nullable=False, default=0)
    completion_tokens: Mapped[int] = mapped_column(nullable=False, default=0)
    estimated_cost_usd: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    source_calls: Mapped[int] = mapped_column(nullable=False, default=0)
    cache_hits: Mapped[int] = mapped_column(nullable=False, default=0)
    leads_found: Mapped[int] = mapped_column(nullable=False, default=0)
    verified_independent_count: Mapped[int] = mapped_column(nullable=False, default=0)
    high_priority_rcm_count: Mapped[int] = mapped_column(nullable=False, default=0)
    duplicates_removed: Mapped[int] = mapped_column(nullable=False, default=0)
    duration_ms: Mapped[int | None] = mapped_column()
    error_message: Mapped[str | None] = mapped_column(Text)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_users.id"))
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    result_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON)


class VerificationQueueItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "verification_queue_items"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'in_progress', 'resolved', 'unresolved', 'skipped')"
        ),
        Index("ix_verification_queue_priority", "status", "priority_score"),
        Index("ix_verification_queue_subject", "subject_id", "field_name"),
    )

    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    field_name: Mapped[str] = mapped_column(String(120), nullable=False)
    issue_category: Mapped[str] = mapped_column(String(80), nullable=False)
    priority_score: Mapped[float] = mapped_column(Float, nullable=False, default=50.0)
    expected_value: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    recommended_action: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    attempts: Mapped[int] = mapped_column(nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class LeadFeedbackEvent(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "lead_feedback_events"
    __table_args__ = (
        Index("ix_lead_feedback_subject_type", "subject_id", "feedback_type"),
        Index("ix_lead_feedback_created", "created_at"),
    )

    subject_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("research_subjects.id", ondelete="RESTRICT"), nullable=False
    )
    feedback_type: Mapped[str] = mapped_column(String(60), nullable=False)
    outcome_value: Mapped[str | None] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    source_name: Mapped[str | None] = mapped_column(String(160))
    strategy_version_tag: Mapped[str | None] = mapped_column(String(60))
    scoring_version: Mapped[str | None] = mapped_column(String(40))
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("app_users.id"))
