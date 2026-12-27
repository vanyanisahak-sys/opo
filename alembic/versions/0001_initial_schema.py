"""Initial multi-tenant production schema.

Revision ID: 0001_initial
Revises:
"""
from __future__ import annotations

from alembic import op

from usiar.server.models import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind, checkfirst=True)
    # Every tenant-owned relation is forced through RLS. API-key lookup is
    # permitted only for the presented public prefix until the tenant is known.
    tenant_tables = ("tenants", "projects", "research_jobs", "audit_events", "knowledge_patterns")
    for table in tenant_tables:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING ("
            "id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid"
            if table == "tenants" else
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid) "
            "WITH CHECK (tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid)"
        ) if table != "tenants" else None
        if table == "tenants":
            op.execute(
                "CREATE POLICY tenant_isolation ON tenants "
                "USING (id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid) "
                "WITH CHECK (id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid)"
            )

    op.execute("ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE api_keys FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_key_isolation ON api_keys "
        "USING (tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid "
        "OR prefix = NULLIF(current_setting('usiar.api_key_prefix', true), '')) "
        "WITH CHECK (tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid)"
    )

    op.execute("ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE outbox_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY application_outbox_insert ON outbox_events FOR INSERT TO usiar_app "
        "WITH CHECK ((payload->>'tenant_id')::uuid = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid)"
    )
    op.execute(
        "CREATE POLICY dispatcher_outbox_access ON outbox_events FOR ALL TO usiar_dispatcher "
        "USING (true) WITH CHECK (true)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    for table in ("projects", "research_jobs", "audit_events", "knowledge_patterns"):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    Base.metadata.drop_all(bind=bind, checkfirst=True)
