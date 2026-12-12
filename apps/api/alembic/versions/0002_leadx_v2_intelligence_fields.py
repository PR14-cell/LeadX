"""Add LeadX V2 intelligence columns to existing core and research models.

Revision ID: 0002_leadx_v2_intel
Revises: 0340f5a1c232
Create Date: 2026-12-12 07:15:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa

import app.db.base
from alembic import op

revision: str = "0002_leadx_v2_intel"
down_revision: str | None = "0340f5a1c232"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("research_sources") as batch_op:
        batch_op.add_column(
            sa.Column("reliability_weight", sa.Float(), nullable=False, server_default="0.7")
        )
        batch_op.create_check_constraint(
            "ck_research_sources_reliability_weight",
            "reliability_weight >= 0 AND reliability_weight <= 1",
        )

    with op.batch_alter_table("practices") as batch_op:
        batch_op.add_column(sa.Column("ownership_type", sa.String(length=50), nullable=True))
        batch_op.add_column(sa.Column("confirmed_opening_date", sa.Date(), nullable=True))
        batch_op.add_column(
            sa.Column("estimated_opening_period", sa.String(length=80), nullable=True)
        )
        batch_op.add_column(sa.Column("rcm_opportunity_score", sa.Float(), nullable=True))
        batch_op.add_column(
            sa.Column("verification_reliability_score", sa.Float(), nullable=True)
        )
        batch_op.add_column(sa.Column("service_recommendations", sa.JSON(), nullable=True))

    with op.batch_alter_table("practice_locations") as batch_op:
        batch_op.add_column(sa.Column("phone_type", sa.String(length=40), nullable=True))
        batch_op.add_column(
            sa.Column("phone_verified_at", app.db.base.UTCDateTime(timezone=True), nullable=True)
        )

    with op.batch_alter_table("providers") as batch_op:
        batch_op.add_column(sa.Column("npi_enumeration_date", sa.Date(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("providers") as batch_op:
        batch_op.drop_column("npi_enumeration_date")

    with op.batch_alter_table("practice_locations") as batch_op:
        batch_op.drop_column("phone_verified_at")
        batch_op.drop_column("phone_type")

    with op.batch_alter_table("practices") as batch_op:
        batch_op.drop_column("service_recommendations")
        batch_op.drop_column("verification_reliability_score")
        batch_op.drop_column("rcm_opportunity_score")
        batch_op.drop_column("estimated_opening_period")
        batch_op.drop_column("confirmed_opening_date")
        batch_op.drop_column("ownership_type")

    with op.batch_alter_table("research_sources") as batch_op:
        batch_op.drop_constraint("ck_research_sources_reliability_weight", type_="check")
        batch_op.drop_column("reliability_weight")
