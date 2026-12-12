"""Enable pgvector for future application migrations.

Revision ID: 0001_enable_pgvector
Revises:
"""

from alembic import op

revision = "0001_enable_pgvector"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS vector")


def downgrade() -> None:
    # Keep the extension on downgrade because other database objects may depend on it.
    pass