"""Add tenant-scoped outbox visibility required by INSERT RETURNING.

Revision ID: 0002_outbox_select_policy
Revises: 0001_initial
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_outbox_select_policy"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


_TENANT_CONTEXT = "NULLIF(current_setting('usiar.tenant_id', true), '')::uuid"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("outbox_events")}

    # Existing installations may have applied the earlier initial revision
    # before tenant_id became an explicit outbox column. Recover it from the
    # event envelope; never silently assign or discard an unscoped event.
    if "tenant_id" not in columns:
        op.add_column("outbox_events", sa.Column("tenant_id", sa.Uuid(), nullable=True))

    op.execute(
        "UPDATE outbox_events "
        "SET tenant_id = NULLIF(payload->>'tenant_id', '')::uuid "
        "WHERE tenant_id IS NULL"
    )
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM outbox_events WHERE tenant_id IS NULL) THEN
                RAISE EXCEPTION
                    'Cannot apply outbox tenant isolation: existing outbox rows lack payload.tenant_id';
            END IF;
        END
        $$;
        """
    )
    op.alter_column("outbox_events", "tenant_id", existing_type=sa.Uuid(), nullable=False)

    # Re-inspect after adding the column so this also supports databases where
    # the previous revision created the table without the tenant FK/index.
    inspector = sa.inspect(bind)
    foreign_keys = inspector.get_foreign_keys("outbox_events")
    has_tenant_fk = any(
        fk.get("constrained_columns") == ["tenant_id"]
        and fk.get("referred_table") == "tenants"
        and fk.get("referred_columns") == ["id"]
        for fk in foreign_keys
    )
    if not has_tenant_fk:
        op.create_foreign_key(
            "fk_outbox_events_tenant_id_tenants",
            "outbox_events",
            "tenants",
            ["tenant_id"],
            ["id"],
            ondelete="CASCADE",
        )

    indexes = {index["name"] for index in inspector.get_indexes("outbox_events")}
    if "ix_outbox_tenant_pending" not in indexes:
        op.create_index(
            "ix_outbox_tenant_pending",
            "outbox_events",
            ["tenant_id", "published_at", "created_at"],
        )

    # SQLAlchemy emits INSERT ... RETURNING created_at for the server default.
    # PostgreSQL checks both INSERT WITH CHECK and SELECT visibility for rows
    # returned by DML. Grant only the metadata columns, then make visibility
    # tenant-scoped; payload and other event contents remain unreadable to app.
    op.execute("DROP POLICY IF EXISTS application_outbox_insert ON outbox_events")
    op.execute("DROP POLICY IF EXISTS application_outbox_select ON outbox_events")
    op.execute(
        "CREATE POLICY application_outbox_insert ON outbox_events "
        "FOR INSERT TO usiar_app "
        f"WITH CHECK (tenant_id = {_TENANT_CONTEXT})"
    )
    op.execute(
        "CREATE POLICY application_outbox_select ON outbox_events "
        "FOR SELECT TO usiar_app "
        f"USING (tenant_id = {_TENANT_CONTEXT})"
    )
    op.execute("GRANT SELECT (tenant_id, created_at) ON TABLE outbox_events TO usiar_app")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS application_outbox_select ON outbox_events")
    op.execute("DROP POLICY IF EXISTS application_outbox_insert ON outbox_events")
    op.execute(
        "CREATE POLICY application_outbox_insert ON outbox_events "
        "FOR INSERT TO PUBLIC "
        f"WITH CHECK (tenant_id = {_TENANT_CONTEXT})"
    )
