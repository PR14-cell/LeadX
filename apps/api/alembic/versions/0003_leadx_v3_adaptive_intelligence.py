"""Add LeadX V3 adaptive intelligence, evidence statuses, verification queue, and telemetry schema.

Revision ID: 0003_leadx_v3_adaptive
Revises: 0002_leadx_v2_intel
Create Date: 2026-12-12 08:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.db.base
from alembic import op

revision: str = "0003_leadx_v3_adaptive"
down_revision: str | None = "0002_leadx_v2_intel"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("practices") as batch_op:
        batch_op.add_column(sa.Column("identity_confidence", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("business_existence_confidence", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("contact_accuracy_confidence", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("practice_independence_confidence", sa.Float(), nullable=True)
        )
        batch_op.add_column(sa.Column("scoring_version", sa.String(length=40), nullable=True))

    with op.batch_alter_table("research_sources") as batch_op:
        batch_op.add_column(
            sa.Column("alpha_success", sa.Float(), nullable=False, server_default="4.0")
        )
        batch_op.add_column(
            sa.Column("beta_failure", sa.Float(), nullable=False, server_default="1.0")
        )
        batch_op.add_column(sa.Column("avg_latency_ms", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("avg_cost_usd", sa.Float(), nullable=False, server_default="0.0")
        )
        batch_op.add_column(
            sa.Column("stale_after_days", sa.Integer(), nullable=False, server_default="14")
        )
        batch_op.create_check_constraint(
            "ck_research_sources_alpha_beta",
            "alpha_success > 0 AND beta_failure > 0",
        )
        batch_op.create_check_constraint(
            "ck_research_sources_stale_days",
            "stale_after_days > 0",
        )

    with op.batch_alter_table("research_evidence") as batch_op:
        batch_op.add_column(
            sa.Column("first_observed_at", app.db.base.UTCDateTime(timezone=True), nullable=True)
        )
        batch_op.add_column(sa.Column("extraction_method", sa.String(length=60), nullable=True))
        batch_op.add_column(sa.Column("conflicting_values", sa.JSON(), nullable=True))

    op.create_table(
        "strategy_configs",
        sa.Column("version_tag", sa.String(length=60), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("source_priors", sa.JSON(), nullable=False),
        sa.Column("decision_thresholds", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("is_baseline", sa.Boolean(), nullable=False),
        sa.Column("parent_version_tag", sa.String(length=60), nullable=True),
        sa.Column("metrics_snapshot", sa.JSON(), nullable=True),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_user_id"], ["app_users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version_tag"),
    )
    op.create_index("ix_strategy_configs_active", "strategy_configs", ["is_active"], unique=False)

    op.create_table(
        "scoring_weight_versions",
        sa.Column("version_tag", sa.String(length=40), nullable=False),
        sa.Column("weights", sa.JSON(), nullable=False),
        sa.Column("identity_gate_threshold", sa.Float(), nullable=False),
        sa.Column("calibration_notes", sa.Text(), nullable=True),
        sa.Column("evaluation_metrics", sa.JSON(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("version_tag"),
    )
    op.create_index(
        "ix_scoring_weight_versions_active",
        "scoring_weight_versions",
        ["is_active"],
        unique=False,
    )

    op.create_table(
        "discovery_runs",
        sa.Column("query_summary", sa.String(length=500), nullable=False),
        sa.Column("request_payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("strategy_version_tag", sa.String(length=60), nullable=True),
        sa.Column("cursor_state", sa.JSON(), nullable=False),
        sa.Column("prompt_tokens", sa.Integer(), nullable=False),
        sa.Column("completion_tokens", sa.Integer(), nullable=False),
        sa.Column("estimated_cost_usd", sa.Float(), nullable=False),
        sa.Column("source_calls", sa.Integer(), nullable=False),
        sa.Column("cache_hits", sa.Integer(), nullable=False),
        sa.Column("leads_found", sa.Integer(), nullable=False),
        sa.Column("verified_independent_count", sa.Integer(), nullable=False),
        sa.Column("high_priority_rcm_count", sa.Integer(), nullable=False),
        sa.Column("duplicates_removed", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("started_at", app.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column("finished_at", app.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column("result_summary", sa.JSON(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'paused', 'succeeded', 'failed', 'cancelled')"
        ),
        sa.ForeignKeyConstraint(["requested_by_user_id"], ["app_users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_discovery_runs_status_time",
        "discovery_runs",
        ["status", "created_at"],
        unique=False,
    )

    op.create_table(
        "verification_queue_items",
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("field_name", sa.String(length=120), nullable=False),
        sa.Column("issue_category", sa.String(length=80), nullable=False),
        sa.Column("priority_score", sa.Float(), nullable=False),
        sa.Column("expected_value", sa.Float(), nullable=False),
        sa.Column("recommended_action", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column("resolved_at", app.db.base.UTCDateTime(timezone=True), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'in_progress', 'resolved', 'unresolved', 'skipped')"
        ),
        sa.ForeignKeyConstraint(["subject_id"], ["research_subjects.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_verification_queue_priority",
        "verification_queue_items",
        ["status", "priority_score"],
        unique=False,
    )
    op.create_index(
        "ix_verification_queue_subject",
        "verification_queue_items",
        ["subject_id", "field_name"],
        unique=False,
    )

    op.create_table(
        "lead_feedback_events",
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("feedback_type", sa.String(length=60), nullable=False),
        sa.Column("outcome_value", sa.String(length=120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source_name", sa.String(length=160), nullable=True),
        sa.Column("strategy_version_tag", sa.String(length=60), nullable=True),
        sa.Column("scoring_version", sa.String(length=40), nullable=True),
        sa.Column("actor_user_id", sa.Uuid(), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("created_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.Column("updated_at", app.db.base.UTCDateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actor_user_id"], ["app_users.id"]),
        sa.ForeignKeyConstraint(["subject_id"], ["research_subjects.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_lead_feedback_created", "lead_feedback_events", ["created_at"], unique=False
    )
    op.create_index(
        "ix_lead_feedback_subject_type",
        "lead_feedback_events",
        ["subject_id", "feedback_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_lead_feedback_subject_type", table_name="lead_feedback_events")
    op.drop_index("ix_lead_feedback_created", table_name="lead_feedback_events")
    op.drop_table("lead_feedback_events")

    op.drop_index("ix_verification_queue_subject", table_name="verification_queue_items")
    op.drop_index("ix_verification_queue_priority", table_name="verification_queue_items")
    op.drop_table("verification_queue_items")

    op.drop_index("ix_discovery_runs_status_time", table_name="discovery_runs")
    op.drop_table("discovery_runs")

    op.drop_index("ix_scoring_weight_versions_active", table_name="scoring_weight_versions")
    op.drop_table("scoring_weight_versions")

    op.drop_index("ix_strategy_configs_active", table_name="strategy_configs")
    op.drop_table("strategy_configs")

    with op.batch_alter_table("research_evidence") as batch_op:
        batch_op.drop_column("conflicting_values")
        batch_op.drop_column("extraction_method")
        batch_op.drop_column("first_observed_at")

    with op.batch_alter_table("research_sources") as batch_op:
        batch_op.drop_constraint("ck_research_sources_stale_days", type_="check")
        batch_op.drop_constraint("ck_research_sources_alpha_beta", type_="check")
        batch_op.drop_column("stale_after_days")
        batch_op.drop_column("avg_cost_usd")
        batch_op.drop_column("avg_latency_ms")
        batch_op.drop_column("beta_failure")
        batch_op.drop_column("alpha_success")

    with op.batch_alter_table("practices") as batch_op:
        batch_op.drop_column("scoring_version")
        batch_op.drop_column("practice_independence_confidence")
        batch_op.drop_column("contact_accuracy_confidence")
        batch_op.drop_column("business_existence_confidence")
        batch_op.drop_column("identity_confidence")
