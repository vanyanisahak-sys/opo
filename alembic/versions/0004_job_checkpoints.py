"""Add durable job checkpoints and worker heartbeats.

Revision ID: 0004_job_checkpoints
Revises: 0003_outbox_select_policy
"""
from __future__ import annotations

from alembic import op

revision = "0004_job_checkpoints"
down_revision = "0003_outbox_select_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The initial migration builds tables from the current SQLAlchemy metadata.
    # IF NOT EXISTS therefore supports both fresh installs (where metadata may
    # already include these fields) and upgrades from an existing 0003 schema.
    op.execute("ALTER TABLE research_jobs ADD COLUMN IF NOT EXISTS checkpoint JSONB")
    op.execute("ALTER TABLE research_jobs ADD COLUMN IF NOT EXISTS heartbeat_at TIMESTAMPTZ")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_jobs_status_heartbeat "
        "ON research_jobs (status, heartbeat_at)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_jobs_status_heartbeat")
    op.execute("ALTER TABLE research_jobs DROP COLUMN IF EXISTS heartbeat_at")
    op.execute("ALTER TABLE research_jobs DROP COLUMN IF EXISTS checkpoint")
