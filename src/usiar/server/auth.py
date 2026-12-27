"""Tenant-scoped API key provisioning and authentication."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from .config import Settings
from .models import APIKey, Tenant


@dataclass(frozen=True, slots=True)
class Principal:
    tenant_id: uuid.UUID
    key_id: uuid.UUID
    scopes: frozenset[str]
    key_name: str

    def require(self, scope: str) -> None:
        if scope not in self.scopes and "*" not in self.scopes:
            raise PermissionError(f"missing required scope: {scope}")


def _digest(secret: str, pepper: str) -> str:
    return hmac.new(pepper.encode(), secret.encode(), hashlib.sha256).hexdigest()


def create_tenant(session: Session, name: str, slug: str) -> Tenant:
    if not name.strip() or not slug or not slug.replace("-", "").replace("_", "").isalnum():
        raise ValueError("tenant name and slug are invalid")
    tenant = Tenant(name=name.strip(), slug=slug.lower())
    session.add(tenant)
    session.flush()
    return tenant


ALLOWED_SCOPES = frozenset({
    "projects:read", "projects:write",
    "research:read", "research:write",
    "knowledge:read", "knowledge:review", "telemetry:write",
    "keys:manage",
})


def issue_api_key(
    session: Session,
    settings: Settings,
    tenant_id: uuid.UUID,
    name: str,
    scopes: list[str],
    ttl_days: int | None = None,
) -> tuple[APIKey, str]:
    pepper = settings.api_key_pepper.get_secret_value()
    if len(pepper.encode()) < 32:
        raise ValueError("USIAR_API_KEY_PEPPER must contain at least 32 bytes before issuing API keys")
    if not name.strip() or not scopes or any(not isinstance(scope, str) or scope not in ALLOWED_SCOPES for scope in scopes):
        raise ValueError("API key name and valid scopes are required")
    if ttl_days is not None and not 1 <= ttl_days <= 3650:
        raise ValueError("API key TTL must be between 1 and 3650 days")
    session.execute(text("SELECT set_config('usiar.tenant_id', :tenant_id, true)"), {"tenant_id": str(tenant_id)})
    if session.get(Tenant, tenant_id) is None:
        raise ValueError("tenant does not exist")
    prefix = secrets.token_hex(8)
    secret = secrets.token_urlsafe(32)
    raw = f"usi_live_{prefix}.{secret}"
    key = APIKey(
        tenant_id=tenant_id, prefix=prefix, secret_digest=_digest(secret, pepper),
        name=name.strip(), scopes=sorted(set(scopes)),
        expires_at=datetime.now(timezone.utc) + timedelta(days=ttl_days or settings.api_key_default_ttl_days),
    )
    session.add(key)
    session.flush()
    return key, raw


def authenticate_api_key(session: Session, settings: Settings, raw: str) -> Principal | None:
    if not isinstance(raw, str) or len(raw) > 256 or not raw.startswith("usi_live_"):
        return None
    try:
        prefix, secret = raw[len("usi_live_"):].split(".", 1)
    except ValueError:
        return None
    if len(prefix) != 16 or not secret:
        return None
    session.execute(text("SELECT set_config('usiar.api_key_prefix', :prefix, true)"), {"prefix": prefix})
    key = session.scalar(select(APIKey).where(APIKey.prefix == prefix, APIKey.active.is_(True)))
    if key is None:
        # Do a dummy MAC to keep invalid-prefix requests closer in cost to valid ones.
        _digest(secret, settings.api_key_pepper.get_secret_value())
        return None
    expected = _digest(secret, settings.api_key_pepper.get_secret_value())
    if not hmac.compare_digest(expected, key.secret_digest):
        return None
    now = datetime.now(timezone.utc)
    if key.expires_at is not None and key.expires_at <= now:
        return None
    session.execute(text("SELECT set_config('usiar.tenant_id', :tenant_id, true)"), {"tenant_id": str(key.tenant_id)})
    tenant = session.get(Tenant, key.tenant_id)
    if tenant is None or not tenant.active:
        return None
    key.last_used_at = now
    session.flush()
    return Principal(key.tenant_id, key.id, frozenset(key.scopes), key.name)
