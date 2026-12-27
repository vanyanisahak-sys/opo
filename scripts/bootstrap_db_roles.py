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
    if not dsn or not app_password or not dispatcher_password:
        raise SystemExit("migration DSN and runtime/dispatcher passwords are required")
    for name in (app_user, dispatcher_user):
        if not name.replace("_", "").isalnum() or len(name) > 63:
            raise SystemExit("invalid PostgreSQL role name")
    if app_user == dispatcher_user:
        raise SystemExit("runtime and dispatcher roles must be distinct")

    with psycopg.connect(dsn, autocommit=True) as connection:
        with connection.cursor() as cursor:
            cursor.execute("SELECT current_user")
            owner = cursor.fetchone()[0]
            for role, password in ((app_user, app_password), (dispatcher_user, dispatcher_password)):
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
            cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(app_user)))
            cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(sql.Identifier(dispatcher_user)))
            cursor.execute(sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(sql.Identifier(app_user)))
            cursor.execute(sql.SQL("REVOKE SELECT, UPDATE, DELETE ON TABLE outbox_events FROM {}").format(sql.Identifier(app_user)))
            cursor.execute(sql.SQL("GRANT INSERT ON TABLE outbox_events TO {}").format(sql.Identifier(app_user)))
            cursor.execute(sql.SQL("GRANT SELECT, UPDATE ON TABLE outbox_events TO {}").format(sql.Identifier(dispatcher_user)))
            cursor.execute(sql.SQL("GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {}").format(sql.Identifier(app_user)))
            cursor.execute(sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}").format(sql.Identifier(owner), sql.Identifier(app_user)))
            cursor.execute(sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT INSERT ON TABLES TO {}").format(sql.Identifier(owner), sql.Identifier(app_user)))
            cursor.execute(sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT SELECT, UPDATE ON TABLES TO {}").format(sql.Identifier(owner), sql.Identifier(dispatcher_user)))
            cursor.execute(sql.SQL("ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO {}").format(sql.Identifier(owner), sql.Identifier(app_user)))
    print("Restricted PostgreSQL roles are ready.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
