"""RQ worker that executes tenant-scoped research jobs from PostgreSQL."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from redis import Redis
from rq import Queue, Worker, get_current_job
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..contracts import ProblemCase
from ..engine import ResearchCancelled, ResearchEngine
from .audit import record_event
from .config import Settings
from .db import build_engine, build_session_factory, set_tenant_context
from .knowledge import PostgresKnowledgeStore
from .models import Project, ResearchJob, RuntimeEvent
from .observability import JOBS_COMPLETED, WORKER_DURATION, configure_otel_logging, configure_worker_tracing
from .storage import ArtifactStore

logger = logging.getLogger("usiar.worker")


class PermanentJobError(RuntimeError):
    """A deterministic job error that should not consume the RQ retry budget."""


def _ensure_remote_sandbox_supported(payload: dict[str, Any]) -> None:
    """Fail old queued requests rather than silently skipping sandbox verification."""
    if payload.get("verification_image") is not None or payload.get("verification_command") is not None:
        raise PermanentJobError("remote_sandbox_runner_not_implemented")


_STAGE_PROGRESS = {
    "starting": 1,
    "profiling": 5,
    "detectors": 10,
    "retrieval": 15,
    "discovery": 30,
    "skeptical_review": 50,
    "synthesis": 65,
    "verification": 80,
    "knowledge_persistence": 92,
    "completed": 99,
}


def _check_job_cancelled(factory, tenant_id: uuid.UUID, job_id: uuid.UUID) -> bool:
    """Read the committed cancellation flag in a short, tenant-scoped transaction."""
    with factory() as session:
        set_tenant_context(session, tenant_id)
        row = session.execute(
            select(ResearchJob.cancel_requested, ResearchJob.status).where(
                ResearchJob.id == job_id,
                ResearchJob.tenant_id == tenant_id,
            )
        ).one_or_none()
        return row is None or bool(row.cancel_requested) or row.status == "cancelled"


def _persist_job_checkpoint(factory, tenant_id: uuid.UUID, job_id: uuid.UUID, stage: str) -> None:
    """Commit a bounded stage checkpoint independently of the long research transaction."""
    now = datetime.now(timezone.utc)
    with factory.begin() as session:
        set_tenant_context(session, tenant_id)
        job = session.scalar(
            select(ResearchJob).where(
                ResearchJob.id == job_id,
                ResearchJob.tenant_id == tenant_id,
            ).with_for_update()
        )
        if job is None or job.cancel_requested or job.status == "cancelled":
            raise ResearchCancelled("research cancellation requested")
        job.checkpoint = {
            "stage": stage,
            "progress_percent": _STAGE_PROGRESS.get(stage, 50),
            "updated_at": now.isoformat(),
        }
        job.heartbeat_at = now


def _load_project(settings: Settings, artifacts: ArtifactStore, project: Project, destination: Path) -> Path:
    from .archive import safe_extract_project
    with tempfile.TemporaryDirectory(prefix="usiar-artifact-") as tmp:
        archive = Path(tmp) / "source.tar.gz"
        artifacts.download_file(project.artifact_key, archive)
        from .archive import calculate_sha256
        if calculate_sha256(archive) != project.artifact_sha256:
            raise PermanentJobError("project_artifact_checksum_mismatch")
        safe_extract_project(archive, destination, settings)
    return destination


def process_research_job(job_id: str, tenant_id: str) -> dict[str, Any]:
    settings = Settings()
    engine = build_engine(settings)
    factory = build_session_factory(engine)
    artifacts = ArtifactStore(settings)
    job_uuid = uuid.UUID(job_id)
    tenant_uuid = uuid.UUID(tenant_id)
    started = time.monotonic()
    current = get_current_job()
    trace_span = None
    trace_scope = None
    try:
        with factory.begin() as session:
            set_tenant_context(session, tenant_uuid)
            job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_uuid, ResearchJob.tenant_id == tenant_uuid).with_for_update())
            if job is None:
                return {"status": "missing"}
            if job.status == "cancelled" or job.cancel_requested:
                now = datetime.now(timezone.utc)
                job.status = "cancelled"
                job.checkpoint = {"stage": "cancelled", "progress_percent": 100, "updated_at": now.isoformat()}
                job.heartbeat_at = now
                job.completed_at = now
                return {"status": "cancelled"}
            if job.status == "completed":
                return {"status": "completed"}
            now = datetime.now(timezone.utc)
            job.status = "running"
            job.attempts += 1
            job.started_at = now
            job.heartbeat_at = now
            job.checkpoint = {"stage": "starting", "progress_percent": 1, "updated_at": now.isoformat()}
            tenant_id = job.tenant_id
            payload = dict(job.payload)
            _ensure_remote_sandbox_supported(payload)
            project_id = job.project_id
            record_event(session, tenant_id, "research.started", "research_job", str(job.id))
        if settings.otel_enabled:
            from opentelemetry import propagate, trace
            parent_context = propagate.extract(payload.get("trace_context", {}))
            trace_span = trace.get_tracer(settings.service_name).start_span(
                "usiar.research_job", context=parent_context,
                attributes={"usiar.job_id": job_id, "usiar.tenant_id": str(tenant_uuid)},
            )
            trace_scope = trace.use_span(trace_span, end_on_exit=False)
            trace_scope.__enter__()
        with factory() as session:
            set_tenant_context(session, tenant_uuid)
            project_root = None
            telemetry_query = select(RuntimeEvent).where(RuntimeEvent.tenant_id == tenant_uuid)
            if project_id:
                telemetry_query = telemetry_query.where(RuntimeEvent.project_id == project_id)
            telemetry_rows = session.scalars(
                telemetry_query.order_by(RuntimeEvent.occurred_at.desc()).limit(500)
            ).all()
            runtime_events = [
                {
                    "service_name": event.service_name, "event_type": event.event_type,
                    "severity": event.severity, "message": event.message,
                    "occurred_at": event.occurred_at.isoformat(),
                    "trace_id": event.trace_id, "span_id": event.span_id,
                    "attributes": event.attributes,
                }
                for event in telemetry_rows
            ]
            if project_id:
                project = session.scalar(select(Project).where(Project.id == project_id, Project.tenant_id == tenant_id, Project.status == "ready"))
                if project is None:
                    raise PermanentJobError("project_not_found")
                settings.workspace_root.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory(prefix=f"job-{job_id}-", dir=settings.workspace_root) as workspace:
                    project_root = _load_project(settings, artifacts, project, Path(workspace) / "source")
                    case_data = dict(payload["case"])
                    case_data["project_root"] = str(project_root)
                    case = ProblemCase.from_dict(case_data)
                    store = PostgresKnowledgeStore(session, tenant_id)
                    report = ResearchEngine(store).research(
                        case, project_root=str(project_root),
                        include_source_context=bool(payload.get("include_source_context", False)),
                        verification_image=payload.get("verification_image"),
                        verification_command=payload.get("verification_command"),
                        verification_timeout=int(payload.get("verification_timeout", 300)),
                        runtime_events=runtime_events,
                        cancel_check=lambda: _check_job_cancelled(factory, tenant_uuid, job_uuid),
                        progress_callback=lambda stage: _persist_job_checkpoint(factory, tenant_uuid, job_uuid, stage),
                    )
                    result = report.to_dict()
            else:
                case_data = dict(payload["case"])
                case_data["project_root"] = None
                case = ProblemCase.from_dict(case_data)
                store = PostgresKnowledgeStore(session, tenant_id)
                report = ResearchEngine(store).research(
                    case,
                    runtime_events=runtime_events,
                    cancel_check=lambda: _check_job_cancelled(factory, tenant_uuid, job_uuid),
                    progress_callback=lambda stage: _persist_job_checkpoint(factory, tenant_uuid, job_uuid, stage),
                )
                result = report.to_dict()
            session.commit()
        with factory.begin() as session:
            set_tenant_context(session, tenant_uuid)
            job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_uuid, ResearchJob.tenant_id == tenant_uuid).with_for_update())
            if job is None:
                return {"status": "missing"}
            now = datetime.now(timezone.utc)
            cancelled = job.cancel_requested
            job.status = "cancelled" if cancelled else "completed"
            if trace_span is not None:
                trace_span.set_attribute("usiar.report_status", "cancelled" if cancelled else result.get("status", "unknown"))
            job.result = None if cancelled else result
            job.error_code = None
            job.completed_at = now
            job.heartbeat_at = now
            job.checkpoint = {
                "stage": "cancelled" if cancelled else "completed",
                "progress_percent": 100,
                "updated_at": now.isoformat(),
            }
            record_event(
                session, tenant_id,
                "research.cancelled" if cancelled else "research.completed",
                "research_job", str(job.id),
                event_data={} if cancelled else {"report_status": result.get("status")},
            )
            terminal_status = job.status
        JOBS_COMPLETED.labels(terminal_status).inc()
        if terminal_status == "cancelled":
            return {"status": "cancelled"}
        return {"status": "completed", "report_status": result.get("status")}
    except ResearchCancelled:
        now = datetime.now(timezone.utc)
        with factory.begin() as session:
            set_tenant_context(session, tenant_uuid)
            job = session.scalar(
                select(ResearchJob).where(
                    ResearchJob.id == job_uuid,
                    ResearchJob.tenant_id == tenant_uuid,
                ).with_for_update()
            )
            if job is not None:
                job.status = "cancelled"
                job.cancel_requested = True
                job.result = None
                job.error_code = None
                job.completed_at = now
                job.heartbeat_at = now
                job.checkpoint = {
                    "stage": "cancelled",
                    "progress_percent": 100,
                    "updated_at": now.isoformat(),
                }
                record_event(session, tenant_uuid, "research.cancelled", "research_job", str(job.id))
        JOBS_COMPLETED.labels("cancelled").inc()
        logger.info("research_job_cancelled", extra={"job_id": job_id})
        return {"status": "cancelled"}
    except Exception as exc:
        if trace_span is not None:
            from opentelemetry.trace import Status, StatusCode
            trace_span.record_exception(exc)
            trace_span.set_status(Status(StatusCode.ERROR, type(exc).__name__))
        retrying = bool(current and getattr(current, "retries_left", 0) > 0 and not isinstance(exc, PermanentJobError))
        with factory.begin() as session:
            set_tenant_context(session, tenant_uuid)
            job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_uuid, ResearchJob.tenant_id == tenant_uuid).with_for_update())
            if job is not None:
                now = datetime.now(timezone.utc)
                job.status = "retrying" if retrying else "failed"
                job.error_code = type(exc).__name__
                job.heartbeat_at = now
                previous = dict(job.checkpoint or {})
                job.checkpoint = {
                    **previous,
                    "stage": "retrying" if retrying else "failed",
                    "progress_percent": int(previous.get("progress_percent", 0)),
                    "updated_at": now.isoformat(),
                }
                if not retrying:
                    job.completed_at = now
                record_event(session, job.tenant_id, "research.retrying" if retrying else "research.failed", "research_job", str(job.id), event_data={"error_code": type(exc).__name__})
        JOBS_COMPLETED.labels("retrying" if retrying else "failed").inc()
        logger.exception("research_job_failed", extra={"job_id": job_id, "error_code": type(exc).__name__})
        raise
    finally:
        if trace_scope is not None:
            trace_scope.__exit__(None, None, None)
        if trace_span is not None:
            trace_span.end()
        WORKER_DURATION.observe(time.monotonic() - started)
        engine.dispose()


def run_worker() -> None:
    from prometheus_client import start_http_server
    settings = Settings()
    start_http_server(settings.worker_metrics_port, addr="0.0.0.0")
    redis_client = Redis.from_url(settings.redis_url)
    queue = Queue("usiar:research", connection=redis_client, default_timeout=settings.job_timeout_seconds)
    worker = Worker([queue], connection=redis_client)
    worker.work(with_scheduler=False, logging_level=settings.log_level.upper())


if __name__ == "__main__":
    run_worker()
