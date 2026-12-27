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

    # The runtime application role is NOSUPERUSER, NOBYPASSRLS and does not
    # own these tables. FORCE makes the policy apply to the table owner too.
    # The operator is a separate non-BYPASSRLS role, limited by SQL grants
    # to tenant and API-key provisioning. These policies do not expose data
    # to the regular API or worker roles.
    op.execute(
        "CREATE POLICY operator_tenant_read ON tenants "
        "FOR SELECT TO usiar_operator USING (true)"
    )
    op.execute(
        "CREATE POLICY operator_tenant_insert ON tenants "
        "FOR INSERT TO usiar_operator WITH CHECK (true)"
    )

    for table in ("tenants", "projects", "research_jobs", "audit_events", "knowledge_patterns", "runtime_events"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        if table == "tenants":
            using = "id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid"
            check = using
        else:
            using = "tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid"
            check = using
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            f"USING ({using}) WITH CHECK ({check})"
        )

    # API-key authentication initially knows only the presented random prefix.
    # After the prefix has selected a key, the application sets tenant_id and
    # all subsequent key access is tenant constrained.
    op.execute("ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE api_keys FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY tenant_key_isolation ON api_keys "
        "USING ("
        "tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid "
        "OR prefix = NULLIF(current_setting('usiar.api_key_prefix', true), '')"
        ") "
        "WITH CHECK (tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid)"
    )

    # API requests may append an event in the same transaction as a job.
    # Only the separately scoped dispatcher can scan and publish the queue.
    op.execute("ALTER TABLE outbox_events ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE outbox_events FORCE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY application_outbox_insert ON outbox_events "
        "FOR INSERT TO usiar_app "
        "WITH CHECK (tenant_id = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid)"
    )
    op.execute(
        "CREATE POLICY dispatcher_outbox_access ON outbox_events "
        "FOR ALL TO usiar_dispatcher USING (true) WITH CHECK (true)"
    )

    # Narrow table-level privileges further than the default application
    # DML grants: API may append outbox events but cannot inspect or publish them.
    op.execute("REVOKE SELECT, UPDATE, DELETE ON TABLE outbox_events FROM usiar_app")
    op.execute("GRANT INSERT ON TABLE outbox_events TO usiar_app")
    op.execute("GRANT SELECT (tenant_id, created_at) ON TABLE outbox_events TO usiar_app")
    op.execute("GRANT SELECT, UPDATE ON TABLE outbox_events TO usiar_dispatcher")


def downgrade() -> None:
    for table, policies in {
        "tenants": ("tenant_isolation",),
        "projects": ("tenant_isolation",),
        "research_jobs": ("tenant_isolation",),
        "runtime_events": ("tenant_isolation",),
        "audit_events": ("tenant_isolation",),
        "knowledge_patterns": ("tenant_isolation",),
        "api_keys": ("tenant_key_isolation",),
        "outbox_events": ("application_outbox_insert", "dispatcher_outbox_access"),
    }.items():
        for policy in policies:
            op.execute(f"DROP POLICY IF EXISTS {policy} ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")
    Base.metadata.drop_all(bind=op.get_bind(), checkfirst=True)
