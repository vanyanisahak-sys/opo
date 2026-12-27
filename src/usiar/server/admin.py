"""Offline tenant/key provisioning.

Run only from an authenticated operator environment:
python -m usiar.server.admin create-tenant --name Example --slug example
python -m usiar.server.admin issue-key --tenant example --name ci --scopes research:write,research:read
The plaintext key is printed once; store it in a proper secret manager.
"""
from __future__ import annotations

import argparse
import json
import secrets

from sqlalchemy import select

from .auth import create_tenant, issue_api_key
from .config import Settings
from .db import build_engine, build_session_factory
from .models import Tenant


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="usiar-admin")
    sub = parser.add_subparsers(dest="command", required=True)
    tenant = sub.add_parser("create-tenant")
    tenant.add_argument("--name", required=True)
    tenant.add_argument("--slug", required=True)
    key = sub.add_parser("issue-key")
    key.add_argument("--tenant", required=True)
    key.add_argument("--name", required=True)
    key.add_argument("--scopes", required=True)
    key.add_argument("--ttl-days", type=int, default=90)
    revoke = sub.add_parser("revoke-key")
    revoke.add_argument("--tenant", required=True)
    revoke.add_argument("--prefix", required=True)
    args = parser.parse_args(argv)
    settings = Settings()
    if settings.environment == "production" and len(settings.api_key_pepper.get_secret_value().encode()) < 32:
        raise SystemExit("USIAR_API_KEY_PEPPER must be set securely before provisioning")
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    try:
        with factory.begin() as session:
            if args.command == "create-tenant":
                value = create_tenant(session, args.name, args.slug)
                print(json.dumps({"tenant_id": str(value.id), "slug": value.slug}))
            else:
                tenant = session.scalar(select(Tenant).where(Tenant.slug == args.tenant, Tenant.active.is_(True)))
                if tenant is None:
                    raise SystemExit("tenant not found or inactive")
                if args.command == "issue-key":
                    record, raw = issue_api_key(session, settings, tenant.id, args.name, [x.strip() for x in args.scopes.split(",") if x.strip()], args.ttl_days)
                    print(json.dumps({"key_id": str(record.id), "prefix": record.prefix, "api_key": raw, "scopes": record.scopes, "warning": "plaintext key shown once; do not log or commit it"}))
                else:
                    record = session.scalar(select(__import__("usiar.server.models", fromlist=["APIKey"]).APIKey).where(
                        __import__("usiar.server.models", fromlist=["APIKey"]).APIKey.tenant_id == tenant.id,
                        __import__("usiar.server.models", fromlist=["APIKey"]).APIKey.prefix == args.prefix,
                    ))
                    if record is None:
                        raise SystemExit("API key not found")
                    record.active = False
                    print(json.dumps({"key_id": str(record.id), "prefix": record.prefix, "active": False}))
    finally:
        engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
