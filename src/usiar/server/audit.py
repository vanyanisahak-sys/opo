"""Audit event writing; callers commit audit and domain change together."""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from .models import AuditEvent


def record_event(
    session: Session,
    tenant_id: uuid.UUID,
    action: str,
    object_type: str,
    object_id: str | None,
    actor_key_id: uuid.UUID | None = None,
    event_data: dict[str, Any] | None = None,
) -> None:
    session.add(AuditEvent(
        tenant_id=tenant_id, actor_key_id=actor_key_id,
        action=action, object_type=object_type, object_id=object_id,
        event_data=event_data or {},
    ))
