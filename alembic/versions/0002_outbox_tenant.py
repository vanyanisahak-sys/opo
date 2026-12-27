"""Make the outbox explicitly tenant-owned and bind its insert policy to usiar_app.

Revision ID: 0002_outbox_tenant
Revises: 0001_initial
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql

revision = "0002_outbox_tenant"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = inspect(bind)
    columns = {column["name"] for column in inspector.get_columns("outbox_events")}

    if "tenant_id" not in columns:
        op.add_column(
            "outbox_events",
            sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=True),
        )
        # Legacy outbox events created by the research submit endpoint already
        # carry tenant_id in their JSON payload. Never guess ownership when
        # that evidence is absent; stop the migration and require operator
        # reconciliation before enforcing tenant isolation.
        op.execute(
            """
            UPDATE outbox_events
               SET tenant_id = NULLIF(payload->>'tenant_id', '')::uuid
             WHERE tenant_id IS NULL
               AND NULLIF(payload->>'tenant_id', '') IS NOT NULL
            """
        )
        missing = bind.execute(
            sa.text("SELECT count(*) FROM outbox_events WHERE tenant_id IS NULL")
        ).scalar_one()
        if missing:
            raise RuntimeError(
                f"Cannot safely assign tenant ownership to {missing} legacy outbox rows; "
                "reconcile or archive them before retrying this migration."
            )
        op.alter_column("outbox_events", "tenant_id", nullable=False)

    foreign_keys = inspect(bind).get_foreign_keys("outbox_events")
    has_tenant_fk = any(
        item.get("constrained_columns") == ["tenant_id"]
        and item.get("referred_table") == "tenants"
        and item.get("referred_columns") == ["id"]
        for item in foreign_keys
    )
    if not has_tenant_fk:
        op.create_foreign_key(
            "fk_outbox_events_tenant_id",
            "outbox_events",
            "tenants",
            ["tenant_id"],
            ["id"],
            ondelete="CASCADE",
        )

    indexes = {item["name"] for item in inspect(bind).get_indexes("outbox_events")}
    if "ix_outbox_tenant_pending" not in indexes:
        op.create_index(
            "ix_outbox_tenant_pending",
            "outbox_events",
            ["tenant_id", "published_at", "created_at"],
        )

    op.execute("DROP POLICY IF EXISTS operator_tenant_read ON tenants")
    op.execute("DROP POLICY IF EXISTS operator_tenant_insert ON tenants")
    op.execute(
        "CREATE POLICY operator_tenant_read ON tenants "
        "FOR SELECT TO usiar_operator USING (true)"
    )
    op.execute(
        "CREATE POLICY operator_tenant_insert ON tenants "
        "FOR INSERT TO usiar_operator WITH CHECK (true)"
    )

    op.execute("DROP POLICY IF EXISTS application_outbox_insert ON outbox_events")
    op.execute("DROP POLICY IF EXISTS dispatcher_outbox_access ON outbox_events")
    op.execute("ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE outbox_events FORCE ROW LEVEL SECURITY")
    op.execute(
        """
        CREATE POLICY application_outbox_insert ON outbox_events
        FOR INSERT TO usiar_app
        WITH CHECK (
            tenant_id =
            NULLIF(current_setting('usiar.tenant_id', true), '')::uuid
        )
        """
    )
    op.execute(
        """
        CREATE POLICY dispatcher_outbox_access ON outbox_events
        FOR ALL TO usiar_dispatcher
        USING (true)
        WITH CHECK (true)
        """
    )
    op.execute("REVOKE SELECT, UPDATE, DELETE ON TABLE outbox_events FROM usiar_app")
    op.execute("GRANT INSERT ON TABLE outbox_events TO usiar_app")
    op.execute("GRANT SELECT (tenant_id, created_at) ON TABLE outbox_events TO usiar_app")
    op.execute("GRANT SELECT, UPDATE ON TABLE outbox_events TO usiar_dispatcher")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS application_outbox_insert ON outbox_events")
    op.execute("DROP POLICY IF EXISTS dispatcher_outbox_access ON outbox_events")
    op.execute("ALTER TABLE outbox_events NO FORCE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE outbox_events DISABLE ROW LEVEL SECURITY")
    op.drop_index("ix_outbox_tenant_pending", table_name="outbox_events")
    op.drop_constraint("fk_outbox_events_tenant_id", "outbox_events", type_="foreignkey")
    op.drop_column("outbox_events", "tenant_id")
