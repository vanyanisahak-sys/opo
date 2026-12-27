"""Permit only tenant-scoped outbox metadata in API INSERT RETURNING.

Revision ID: 0003_outbox_select_policy
Revises: 0002_outbox_tenant
"""
from __future__ import annotations

from alembic import op

revision = "0003_outbox_select_policy"
down_revision = "0002_outbox_tenant"
branch_labels = None
depends_on = None


_TENANT_CONTEXT = "NULLIF(current_setting('usiar.tenant_id', true), '')::uuid"


def upgrade() -> None:
    # The API creates an outbox row in the same transaction as its research
    # job. SQLAlchemy requests the server-generated created_at value through
    # INSERT ... RETURNING. PostgreSQL requires both SELECT column privileges
    # and a SELECT RLS policy for a row returned by data-modifying SQL.
    #
    # The app role may observe only tenant metadata for its active tenant.
    # It cannot read event payloads or events owned by another tenant.
    op.execute(
        "CREATE POLICY application_outbox_select ON outbox_events "
        "FOR SELECT TO usiar_app "
        f"USING (tenant_id = {_TENANT_CONTEXT})"
    )
    op.execute("GRANT SELECT (tenant_id, created_at) ON TABLE outbox_events TO usiar_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS application_outbox_select ON outbox_events")
