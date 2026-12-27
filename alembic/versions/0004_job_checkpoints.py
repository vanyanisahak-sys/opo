"""Add durable job checkpoints and worker heartbeats.

Revision ID: 0004_job_checkpoints
Revises: 0003_outbox_select_policy
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_job_checkpoints"
down_revision = "0003_outbox_select_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("research_jobs", sa.Column("checkpoint", postgresql.JSONB(), nullable=True))
    op.add_column("research_jobs", sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index(
        "ix_jobs_status_heartbeat",
        "research_jobs",
        ["status", "heartbeat_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_jobs_status_heartbeat", table_name="research_jobs")
    op.drop_column("research_jobs", "heartbeat_at")
    op.drop_column("research_jobs", "checkpoint")
