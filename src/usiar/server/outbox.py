"""Reliable outbox-to-RQ dispatcher.

The outbox record is committed with the research job. Dispatch is repeatable:
RQ job IDs are deterministic, so a crash between Redis enqueue and PostgreSQL
acknowledgement does not create an unbounded set of duplicate work items.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone

from redis import Redis
from rq import Queue, Retry
from rq.exceptions import DuplicateJobError
from sqlalchemy import func, or_, select
from sqlalchemy.orm import sessionmaker

from .config import Settings
from .db import build_engine, build_session_factory
from .models import OutboxEvent
from .observability import (
    OUTBOX_BATCH_SIZE, OUTBOX_DISPATCH_DURATION, OUTBOX_FAILED,
    OUTBOX_OLDEST_PENDING_AGE, OUTBOX_PENDING_EVENTS, OUTBOX_PUBLISHED,
    OUTBOX_QUARANTINED_EVENTS, configure_otel_logging, configure_worker_tracing,
)

logger = logging.getLogger("usiar.outbox")


class PermanentOutboxError(ValueError):
    """An outbox event that must be quarantined instead of retried forever."""


def dispatch_once(factory: sessionmaker, redis_client: Redis, settings: Settings, batch_size: int = 25) -> int:
    started = time.monotonic()
    published = 0
    queue = Queue("usiar:research", connection=redis_client, default_timeout=settings.job_timeout_seconds)
    with factory.begin() as session:
        pending_filter = (
            OutboxEvent.published_at.is_(None)
            & or_(OutboxEvent.last_error.is_(None), ~OutboxEvent.last_error.like("permanent:%"))
        )
        pending_count, oldest_created_at = session.execute(
            select(func.count(OutboxEvent.id), func.min(OutboxEvent.created_at)).where(pending_filter)
        ).one()
        OUTBOX_PENDING_EVENTS.set(int(pending_count or 0))
        if oldest_created_at is None:
            OUTBOX_OLDEST_PENDING_AGE.set(0)
        else:
            age = max(0.0, (datetime.now(timezone.utc) - oldest_created_at).total_seconds())
            OUTBOX_OLDEST_PENDING_AGE.set(age)
        quarantined_count = session.scalar(
            select(func.count(OutboxEvent.id)).where(
                OutboxEvent.published_at.is_(None),
                OutboxEvent.last_error.like("permanent:%"),
            )
        )
        OUTBOX_QUARANTINED_EVENTS.set(int(quarantined_count or 0))
        events = session.scalars(
            select(OutboxEvent).where(
                OutboxEvent.published_at.is_(None),
                or_(OutboxEvent.last_error.is_(None), ~OutboxEvent.last_error.like("permanent:%")),
            ).order_by(OutboxEvent.created_at).with_for_update(skip_locked=True).limit(batch_size)
        ).all()
        OUTBOX_BATCH_SIZE.observe(len(events))
        for event in events:
            try:
                if event.topic != "research.requested":
                    raise PermanentOutboxError("unsupported_topic")
                # The tenant column is authoritative and is protected by RLS.
                # The payload tenant value is compatibility metadata only.
                outbox_tenant_id = str(event.tenant_id)
                payload_tenant_id = event.payload.get("tenant_id")
                if payload_tenant_id is not None and str(payload_tenant_id) != outbox_tenant_id:
                    raise PermanentOutboxError("tenant_payload_mismatch")
                job_id = f"usiar-{event.aggregate_id}"
                try:
                    queue.enqueue_call(
                        func="usiar.server.worker.process_research_job",
                        args=(str(event.aggregate_id), outbox_tenant_id),
                        job_id=job_id,
                        retry=Retry(max=settings.job_max_retries, interval=[10, 30, 90]),
                        result_ttl=86400,
                        failure_ttl=604800,
                    )
                except DuplicateJobError:
                    existing = queue.fetch_job(job_id)
                    if existing is None:
                        raise
                event.published_at = datetime.now(timezone.utc)
                event.attempts += 1
                event.last_error = None
                published += 1
                OUTBOX_PUBLISHED.inc()
            except PermanentOutboxError as exc:
                event.attempts += 1
                event.last_error = f"permanent:{exc}"
                OUTBOX_FAILED.inc()
                logger.error(
                    "outbox_event_quarantined",
                    extra={"outbox_id": str(event.id), "reason": str(exc)},
                )
            except Exception as exc:
                event.attempts += 1
                event.last_error = type(exc).__name__
                OUTBOX_FAILED.inc()
                logger.exception("outbox_dispatch_failed", extra={"outbox_id": str(event.id)})
    OUTBOX_DISPATCH_DURATION.observe(time.monotonic() - started)
    return published


def run_forever() -> None:
    from redis import Redis
    from prometheus_client import start_http_server
    settings = Settings()
    start_http_server(settings.dispatcher_metrics_port, addr="0.0.0.0")
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    redis_client = Redis.from_url(settings.redis_url)
    try:
        while True:
            count = dispatch_once(factory, redis_client, settings)
            if count == 0:
                time.sleep(1.0)
    finally:
        redis_client.close()
        engine.dispose()


if __name__ == "__main__":
    run_forever()
