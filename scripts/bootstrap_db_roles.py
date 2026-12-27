"""Create least-privilege PostgreSQL runtime roles.

Run as the migration database owner before migrations and again afterwards.
The application role cannot create/alter schema objects. The dispatcher role
can only read/update the outbox. Secrets are passed through environment vars.
"""
from __future__ import annotations

import os
import sys

import psycopg
from psycopg import sql


def main() -> int:
    dsn = os.environ.get("USIAR_MIGRATION_DATABASE_URL") or os.environ.get("USIAR_DATABASE_URL")
    app_user = os.environ.get("USIAR_RUNTIME_DB_USER", "usiar_app")
    app_password = os.environ.get("USIAR_RUNTIME_DB_PASSWORD")
    dispatcher_user = os.environ.get("USIAR_DISPATCHER_DB_USER", "usiar_dispatcher")
    dispatcher_password = os.environ.get("USIAR_DISPATCHER_DB_PASSWORD")
    operator_user = os.environ.get("USIAR_OPERATOR_DB_USER", "usiar_operator")
    operator_password = os.environ.get("USIAR_OPERATOR_DB_PASSWORD")
    if not dsn or not app_password or not dispatcher_password:
        raise SystemExit("migration DSN and runtime/dispatcher passwords are required")
    if bool(operator_user) != bool(operator_password):
        raise SystemExit("operator role name and password must be configured together")
    dsn = dsn.replace("postgresql+psycopg://", "postgresql://", 1).replace("postgresql+psycopg2://", "postgresql://", 1)
    for name in (app_user, dispatcher_user):
        if not name.replace("_", "").isalnum() or len(name) > 63:
            raise SystemExit("invalid PostgreSQL role name")
    if len({app_user, dispatcher_user, operator_user} - {""}) != (3 if operator_user else 2):
        raise SystemExit("runtime, dispatcher and operator roles must be distinct")

    with psycopg.connect(dsn, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_user")
            owner = cursor.fetchone()[0]
            role_passwords = [(app_user, app_password), (dispatcher_user, dispatcher_password)]
            if operator_user:
                role_passwords.append((operator_user, operator_password))
            for role, password in role_passwords:
                cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
                if cursor.fetchone():
                    cursor.execute(
                        sql.SQL("ALTER ROLE {} WITH LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(
                            sql.Identifier(role), sql.Literal(password)
                        )
                    )
                else:
                    cursor.execute(
                        sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {} NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS").format(
                            sql.Identifier(role), sql.Literal(password)
                        )
                    )
            cursor.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(connection.info.dbname), sql.Identifier(app_user)))
            cursor.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(connection.info.dbname), sql.Identifier(dispatcher_user)))
            if operator_user:
                cursor.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(sql.Identifier(connection.info.dbname), sql.Identifier(operator_user)))
            cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(app_user)))
            cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(dispatcher_user)))
            if operator_user:
                cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(operator_user)))
                cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}").format(sql.Identifier(operator_user)))
                cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}").format(sql.Identifier(operator_user)))
            cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}").format(sql.Identifier(app_user)))
            cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL TABLES IN SCHEMA public FROM {}").format(sql.Identifier(dispatcher_user)))
            cursor.execute(sql.SQL("REVOKE ALL PRIVILEGES ON ALL SEQUENCES IN SCHEMA public FROM {}").format(sql.Identifier(app_user)))
            grants = {
                "tenants": ("GRANT SELECT ON TABLE tenants TO " + app_user,),
                "api_keys": (
                    "GRANT SELECT ON TABLE api_keys TO " + app_user,
                    "GRANT UPDATE (active, last_used_at) ON TABLE api_keys TO " + app_user,
                ),
                "projects": (
                    "GRANT SELECT, INSERT ON TABLE projects TO " + app_user,
                    "GRANT SELECT (created_at) ON TABLE projects TO " + app_user,
                ),
                "research_jobs": (
                    "GRANT SELECT, INSERT, UPDATE ON TABLE research_jobs TO " + app_user,
                    "GRANT SELECT (created_at, updated_at) ON TABLE research_jobs TO " + app_user,
                ),
                "audit_events": (
                    "GRANT INSERT ON TABLE audit_events TO " + app_user,
                    "GRANT SELECT (created_at) ON TABLE audit_events TO " + app_user,
                ),
                "knowledge_patterns": (
                    "GRANT SELECT, INSERT, UPDATE ON TABLE knowledge_patterns TO " + app_user,
                ),
                "runtime_events": (
                    "GRANT SELECT, INSERT ON TABLE runtime_events TO " + app_user,
                    "GRANT SELECT (received_at) ON TABLE runtime_events TO " + app_user,
                ),
                "outbox_events": (
                    "GRANT INSERT ON TABLE outbox_events TO " + app_user,
                    "GRANT SELECT (tenant_id, created_at) ON TABLE outbox_events TO " + app_user,
                    "GRANT SELECT, UPDATE ON TABLE outbox_events TO " + dispatcher_user,
                ),
            }
            for table, statements in grants.items():
                cursor.execute("SELECT to_regclass(%s)", ("public." + table,))
                if cursor.fetchone()[0] is not None:
                    for statement in statements:
                        cursor.execute(statement)
            if operator_user:
                cursor.execute("SELECT to_regclass('public.tenants')")
                if cursor.fetchone()[0] is not None:
                    cursor.execute(sql.SQL("GRANT SELECT, INSERT ON TABLE tenants TO {}").format(sql.Identifier(operator_user)))
                cursor.execute("SELECT to_regclass('public.api_keys')")
                if cursor.fetchone()[0] is not None:
                    cursor.execute(sql.SQL("GRANT SELECT, INSERT ON TABLE api_keys TO {}").format(sql.Identifier(operator_user)))
                    cursor.execute(sql.SQL("GRANT UPDATE (active) ON TABLE api_keys TO {}").format(sql.Identifier(operator_user)))
    print("Restricted PostgreSQL roles are ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
