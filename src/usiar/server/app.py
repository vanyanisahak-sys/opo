"""Tenant-scoped production API.

All project source enters through bounded archive uploads. Client-supplied local
filesystem paths are never trusted. Domain writes and outbox events commit in
one PostgreSQL transaction.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import tempfile
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile, status
from fastapi.responses import JSONResponse, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from redis import Redis
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware

from ..contracts import ProblemCase
from .audit import record_event
from .auth import Principal, authenticate_api_key
from .config import Settings, get_settings
from .db import build_engine, build_session_factory, set_tenant_context
from .models import APIKey, KnowledgePattern, OutboxEvent, Project, ResearchJob, RuntimeEvent
from .observability import HTTP_LATENCY, HTTP_REQUESTS, JOBS_SUBMITTED, TELEMETRY_INGESTED, configure_logging, configure_otel_logging, configure_tracing, request_id
from .rate_limit import RateLimitExceeded, RedisRateLimiter
from .schemas import JobResponse, KnowledgeReview, ProjectResponse, ResearchSubmission, TelemetryBatch, TelemetryIngestResponse
from .storage import ArtifactStore
from .archive import ArchiveRejected, calculate_sha256, safe_extract_project
from ..project import redact_secrets

logger = structlog.get_logger(__name__)
bearer = HTTPBearer(auto_error=False)


class BodyLimitExceeded(Exception):
    pass


class BodySizeLimitMiddleware:
    """Pure ASGI byte counter; it also bounds chunked uploads without Content-Length."""

    def __init__(self, app, request_limit: int, upload_limit: int):
        self.app = app
        self.request_limit = request_limit
        self.upload_limit = upload_limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        limit = self.upload_limit if scope.get("path") == "/v1/projects" else self.request_limit
        consumed = 0
        response_started = False

        async def limited_receive():
            nonlocal consumed
            message = await receive()
            if message["type"] == "http.request":
                consumed += len(message.get("body", b""))
                if consumed > limit:
                    raise BodyLimitExceeded
            return message

        async def tracked_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except BodyLimitExceeded:
            if not response_started:
                body = b'{"error":"request_too_large"}'
                await send({"type": "http.response.start", "status": 413, "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"cache-control", b"no-store"),
                ]})
                await send({"type": "http.response.body", "body": body, "more_body": False})


class RequestContextMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, body_limit: int):
        super().__init__(app)
        self.body_limit = body_limit

    async def dispatch(self, request: Request, call_next):
        start = time.perf_counter()
        incoming = request.headers.get("X-Request-ID", "")
        request_id_value = incoming if re.fullmatch(r"[A-Za-z0-9._-]{8,80}", incoming) else request_id()
        request.state.request_id = request_id_value
        limit = self.body_limit
        if request.url.path == "/v1/projects":
            limit = request.app.state.settings.upload_max_bytes + 1024 * 1024
        length = request.headers.get("content-length")
        if length and length.isdigit() and int(length) > limit:
            return JSONResponse({"error": "request_too_large", "request_id": request_id_value}, status_code=413)
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("http_unhandled_error", request_id=request_id_value, path=request.url.path)
            response = JSONResponse({"error": "internal_error", "request_id": request_id_value}, status_code=500)
        response.headers["X-Request-ID"] = request_id_value
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        duration = time.perf_counter() - start
        route = request.url.path
        HTTP_REQUESTS.labels(request.method, route, str(response.status_code)).inc()
        HTTP_LATENCY.labels(request.method, route).observe(duration)
        return response


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = build_engine(settings)
        factory = build_session_factory(engine)
        redis_client = Redis.from_url(settings.redis_url, decode_responses=True, socket_connect_timeout=3, socket_timeout=3)
        artifact_store = ArtifactStore(settings)
        app.state.db_engine = engine
        app.state.session_factory = factory
        app.state.redis = redis_client
        app.state.rate_limiter = RedisRateLimiter(redis_client, settings.rate_limit_per_minute)
        app.state.artifacts = artifact_store
        log_provider = None
        if settings.otel_enabled:
            configure_tracing(app, engine, settings.service_name, settings.otel_exporter_otlp_endpoint)
            log_provider = configure_otel_logging(settings.service_name, settings.otel_exporter_otlp_endpoint)
        yield
        if log_provider is not None:
            log_provider.force_flush(timeout_millis=5000)
            log_provider.shutdown()
        redis_client.close()
        engine.dispose()

    app = FastAPI(
        title="USIAR API",
        version="1.0.0",
        docs_url="/docs" if settings.environment != "production" else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.environment != "production" else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(RequestContextMiddleware, body_limit=settings.request_max_bytes)
    app.add_middleware(BodySizeLimitMiddleware, request_limit=settings.request_max_bytes, upload_limit=settings.upload_max_bytes + 1024 * 1024)
    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware, allow_origins=settings.cors_origins,
            allow_credentials=False, allow_methods=["GET", "POST", "DELETE"],
            allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Request-ID"],
        )

    def get_db(request: Request):
        factory = getattr(request.app.state, "session_factory", None)
        if factory is None:
            raise HTTPException(503, "database_unavailable")
        session = factory()
        try:
            yield session
        finally:
            session.close()

    def get_principal(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
        session: Session = Depends(get_db),
    ) -> Principal:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})
        principal = authenticate_api_key(session, settings, credentials.credentials)
        if principal is None:
            session.rollback()
            raise HTTPException(401, "unauthorized", headers={"WWW-Authenticate": "Bearer"})
        # Keep the auth transaction open so transaction-local RLS context remains available.
        # Each route reasserts the tenant context immediately before using tenant-owned rows.
        return principal

    def require_scope(scope: str):
        def dependency(principal: Principal = Depends(get_principal)) -> Principal:
            try:
                principal.require(scope)
            except PermissionError:
                raise HTTPException(403, "insufficient_scope")
            return principal
        return dependency

    def enforce_rate_limit(request: Request, principal: Principal):
        try:
            request.app.state.rate_limiter.check(str(principal.tenant_id), "api")
        except RateLimitExceeded:
            raise HTTPException(429, "rate_limit_exceeded", headers={"Retry-After": "60"})
        except Exception:
            logger.exception("rate_limiter_unavailable", tenant_id=str(principal.tenant_id))
            raise HTTPException(503, "rate_limiter_unavailable")

    @app.get("/health/live")
    def live():
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request):
        checks = {}
        try:
            with request.app.state.db_engine.connect() as connection:
                connection.exec_driver_sql("SELECT 1")
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "failed"
        try:
            request.app.state.redis.ping()
            checks["redis"] = "ok"
        except Exception:
            checks["redis"] = "failed"
        try:
            request.app.state.artifacts.check()
            checks["object_store"] = "ok"
        except Exception:
            checks["object_store"] = "failed"
        okay = all(value == "ok" for value in checks.values())
        return JSONResponse({"status": "ok" if okay else "not_ready", "checks": checks}, status_code=200 if okay else 503)

    @app.get("/metrics")
    def metrics(request: Request, authorization: str | None = Header(default=None)):
        expected = settings.metrics_token.get_secret_value() if settings.metrics_token else None
        if expected:
            supplied = authorization or ""
            if not hmac.compare_digest(supplied, f"Bearer {expected}"):
                raise HTTPException(401, "unauthorized")
        elif settings.environment == "production":
            raise HTTPException(404, "not_found")
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.post("/v1/projects", response_model=ProjectResponse, status_code=201)
    async def upload_project(
        request: Request,
        name: str = Header(default="uploaded-project", alias="X-Project-Name"),
        upload: UploadFile = File(...),
        principal: Principal = Depends(require_scope("projects:write")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        if not name.strip() or len(name) > 200:
            raise HTTPException(400, "invalid_project_name")
        if upload.filename and (Path(upload.filename).name != upload.filename or len(upload.filename) > 255):
            raise HTTPException(400, "invalid_filename")
        project_id = uuid.uuid4()
        key = f"tenants/{principal.tenant_id}/projects/{project_id}/source.tar.gz"
        digest = hashlib.sha256()
        size = 0
        try:
            with tempfile.TemporaryDirectory(prefix="usiar-upload-") as tmp:
                archive = Path(tmp) / "source.tar.gz"
                with archive.open("xb") as output:
                    while True:
                        chunk = await upload.read(1024 * 1024)
                        if not chunk:
                            break
                        size += len(chunk)
                        if size > settings.upload_max_bytes:
                            raise HTTPException(413, "upload_too_large")
                        digest.update(chunk)
                        output.write(chunk)
                if size == 0:
                    raise HTTPException(400, "empty_upload")
                # Validate and extract to a disposable directory before accepting the artifact.
                with tempfile.TemporaryDirectory(prefix="usiar-archive-check-") as check_dir:
                    safe_extract_project(archive, Path(check_dir), settings)
                sha = digest.hexdigest()
                with archive.open("rb") as handle:
                    request.app.state.artifacts.put_file(key, handle, size, sha)
            project = Project(
                id=project_id, tenant_id=principal.tenant_id, name=name.strip(),
                artifact_key=key, artifact_sha256=sha, artifact_size=size, status="ready",
            )
            session.add(project)
            record_event(session, principal.tenant_id, "project.uploaded", "project", str(project_id), principal.key_id, {"sha256": sha, "size": size})
            session.commit()
            return ProjectResponse.model_validate(project, from_attributes=True)
        except ArchiveRejected as exc:
            session.rollback()
            raise HTTPException(400, str(exc))
        except HTTPException:
            session.rollback()
            raise
        except Exception:
            session.rollback()
            try:
                request.app.state.artifacts.delete(key)
            except Exception:
                logger.exception("orphaned_project_artifact", key=key)
            logger.exception("project_upload_failed", tenant_id=str(principal.tenant_id))
            raise HTTPException(503, "project_upload_failed")
        finally:
            await upload.close()

    @app.get("/v1/projects/{project_id}", response_model=ProjectResponse)
    def get_project(
        project_id: uuid.UUID,
        request: Request,
        principal: Principal = Depends(require_scope("projects:read")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        project = session.scalar(select(Project).where(
            Project.id == project_id, Project.tenant_id == principal.tenant_id,
            Project.status == "ready",
        ))
        if project is None:
            raise HTTPException(404, "project_not_found")
        return ProjectResponse.model_validate(project, from_attributes=True)

    @app.post("/v1/telemetry/events", response_model=TelemetryIngestResponse, status_code=202)
    def ingest_telemetry(
        body: TelemetryBatch,
        request: Request,
        principal: Principal = Depends(require_scope("telemetry:write")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        if body.project_id is not None:
            project = session.scalar(select(Project).where(
                Project.id == body.project_id,
                Project.tenant_id == principal.tenant_id,
                Project.status == "ready",
            ))
            if project is None:
                raise HTTPException(404, "project_not_found")
        values = []
        for event in body.events:
            safe_attributes = {}
            for key, value in event.attributes.items():
                normalized_key = str(key)[:100]
                lowered = normalized_key.lower()
                if any(marker in lowered for marker in ("password", "secret", "token", "authorization", "cookie", "credential", "api_key", "private_key")):
                    safe_attributes[normalized_key] = "[REDACTED]"
                elif isinstance(value, str):
                    safe_attributes[normalized_key] = redact_secrets(value)[:2000]
                elif isinstance(value, (bool, int, float)) or value is None:
                    safe_attributes[normalized_key] = value
                else:
                    encoded = json.dumps(value, ensure_ascii=False, default=str)
                    safe_attributes[normalized_key] = redact_secrets(encoded)[:2000]
            event_seed = (
                str(event.event_id) if event.event_id else
                json.dumps({
                    "time": event.occurred_at.isoformat(), "service": event.service_name,
                    "type": event.event_type, "severity": event.severity,
                    "message": event.message, "trace_id": event.trace_id, "span_id": event.span_id,
                }, sort_keys=True)
            )
            event_key = hashlib.sha256(
                f"{principal.tenant_id}|{body.project_id}|{event_seed}".encode()
            ).hexdigest()
            occurred_at = event.occurred_at.astimezone(__import__("datetime").timezone.utc)
            values.append({
                "tenant_id": principal.tenant_id,
                "project_id": body.project_id,
                "event_key": event_key,
                "occurred_at": occurred_at,
                "service_name": event.service_name,
                "event_type": event.event_type,
                "severity": event.severity,
                "message": redact_secrets(event.message),
                "trace_id": event.trace_id,
                "span_id": event.span_id,
                "attributes": safe_attributes,
            })
        statement = pg_insert(RuntimeEvent).values(values).on_conflict_do_nothing(
            index_elements=[RuntimeEvent.tenant_id, RuntimeEvent.event_key]
        )
        inserted_ids = session.execute(statement.returning(RuntimeEvent.id)).scalars().all()
        inserted = len(inserted_ids)
        duplicate_count = len(values) - inserted
        if inserted:
            TELEMETRY_INGESTED.inc(inserted)
        record_event(
            session, principal.tenant_id, "telemetry.ingested", "runtime_event_batch",
            None, principal.key_id, {"accepted": inserted, "duplicates": duplicate_count, "project_id": str(body.project_id) if body.project_id else None},
        )
        session.commit()
        return TelemetryIngestResponse(accepted=inserted, duplicates=duplicate_count)

    @app.post("/v1/research-jobs", response_model=JobResponse, status_code=202)
    def submit_research(
        body: ResearchSubmission,
        request: Request,
        idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
        principal: Principal = Depends(require_scope("research:write")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        if idempotency_key is not None and (not 8 <= len(idempotency_key) <= 128 or not re.fullmatch(r"[A-Za-z0-9._:-]+", idempotency_key)):
            raise HTTPException(400, "invalid_idempotency_key")
        try:
            case = ProblemCase.from_dict(body.case)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        # A client cannot select an arbitrary local path on the API host.
        if case.project_root:
            raise HTTPException(400, "project_root_not_accepted_upload_a_project_instead")
        if body.verification_image is not None and body.verification_command is None:
            raise HTTPException(422, "verification_command_required")
        if body.verification_image is not None:
            from ..sandbox import DockerSandbox
            try:
                DockerSandbox(body.verification_image, body.verification_timeout)
            except ValueError as exc:
                raise HTTPException(422, str(exc))
        project = None
        if body.project_id is not None:
            project = session.scalar(select(Project).where(Project.id == body.project_id, Project.tenant_id == principal.tenant_id, Project.status == "ready"))
            if project is None:
                raise HTTPException(404, "project_not_found")
        trace_context = {}
        if settings.otel_enabled:
            from opentelemetry.propagate import inject
            inject(trace_context)
        payload = {
            "case": body.case,
            "trace_context": trace_context,
            "include_source_context": body.include_source_context,
            "verification_image": body.verification_image,
            "verification_command": body.verification_command,
            "verification_timeout": body.verification_timeout,
        }
        job = ResearchJob(
            tenant_id=principal.tenant_id, project_id=body.project_id,
            idempotency_key=idempotency_key, payload=payload,
            max_attempts=settings.job_max_retries,
            checkpoint={"stage": "queued", "progress_percent": 0},
        )
        session.add(job)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            set_tenant_context(session, principal.tenant_id)
            existing = session.scalar(select(ResearchJob).where(
                ResearchJob.tenant_id == principal.tenant_id,
                ResearchJob.idempotency_key == idempotency_key,
            ))
            if existing is not None:
                return JobResponse.model_validate(existing, from_attributes=True)
            raise HTTPException(409, "idempotency_conflict")
        # Reassert and verify transaction-local tenant identity immediately before the outbox write.
        set_tenant_context(session, principal.tenant_id)
        rls_identity = session.execute(text(
            "SELECT current_user, current_setting('usiar.tenant_id', true)"
        )).one()
        if rls_identity[1] != str(principal.tenant_id):
            raise HTTPException(500, "tenant_context_not_active")
        if rls_identity[0] != "usiar_app":
            raise HTTPException(500, "unexpected_runtime_database_role")
        session.add(OutboxEvent(tenant_id=principal.tenant_id, topic="research.requested", aggregate_id=job.id, payload={"job_id": str(job.id), "tenant_id": str(principal.tenant_id)}))
        record_event(session, principal.tenant_id, "research.submitted", "research_job", str(job.id), principal.key_id, {"project_id": str(project.id) if project else None})
        session.commit()
        JOBS_SUBMITTED.inc()
        return JobResponse.model_validate(job, from_attributes=True)

    @app.get("/v1/research-jobs/{job_id}", response_model=JobResponse)
    def get_research_job(
        job_id: uuid.UUID,
        request: Request,
        principal: Principal = Depends(require_scope("research:read")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_id, ResearchJob.tenant_id == principal.tenant_id))
        if job is None:
            raise HTTPException(404, "job_not_found")
        return JobResponse.model_validate(job, from_attributes=True)

    @app.post("/v1/research-jobs/{job_id}/cancel", response_model=JobResponse)
    def cancel_research_job(
        job_id: uuid.UUID,
        request: Request,
        principal: Principal = Depends(require_scope("research:write")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_id, ResearchJob.tenant_id == principal.tenant_id).with_for_update())
        if job is None:
            raise HTTPException(404, "job_not_found")
        now = __import__("datetime").datetime.now(__import__("datetime").timezone.utc)
        if job.status in {"queued", "retrying"}:
            job.status = "cancelled"
            job.completed_at = now
            job.heartbeat_at = now
            job.checkpoint = {
                "stage": "cancelled",
                "progress_percent": 100,
                "updated_at": now.isoformat(),
            }
            action = "research.cancelled"
        elif job.status == "running":
            job.cancel_requested = True
            action = "research.cancel_requested"
        else:
            # Terminal jobs cannot be cancelled retroactively.
            return JobResponse.model_validate(job, from_attributes=True)
        # Assign updated_at explicitly and materialize a detached response
        # before committing; the ORM state must not be lazily reloaded after
        # the transaction-local tenant RLS context has ended.
        job.updated_at = now
        record_event(session, principal.tenant_id, action, "research_job", str(job.id), principal.key_id)
        session.flush()
        response = JobResponse.model_validate(job, from_attributes=True)
        session.commit()
        return response

    @app.post("/v1/api-keys/{key_id}/revoke")
    def revoke_api_key(
        key_id: uuid.UUID,
        request: Request,
        principal: Principal = Depends(require_scope("keys:manage")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        key = session.scalar(select(APIKey).where(
            APIKey.id == key_id, APIKey.tenant_id == principal.tenant_id,
        ).with_for_update())
        if key is None:
            raise HTTPException(404, "api_key_not_found")
        if key.id == principal.key_id:
            raise HTTPException(409, "cannot_revoke_current_api_key")
        key.active = False
        record_event(session, principal.tenant_id, "api_key.revoked", "api_key", str(key.id), principal.key_id)
        session.commit()
        return {"key_id": str(key.id), "active": False}

    @app.get("/v1/knowledge")
    def search_knowledge(
        request: Request,
        q: str,
        limit: int = 20,
        status_filter: str = "all",
        principal: Principal = Depends(require_scope("knowledge:read")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        if not q.strip() or not 1 <= limit <= 100 or status_filter not in {"all", "verified"}:
            raise HTTPException(400, "invalid_search_parameters")
        from .knowledge import PostgresKnowledgeStore
        rows = PostgresKnowledgeStore(session, principal.tenant_id).search(q, limit, include_proposed=status_filter == "all")
        return {"results": rows}

    @app.post("/v1/knowledge/{pattern_id}/review")
    def review_knowledge(
        pattern_id: str,
        body: KnowledgeReview,
        request: Request,
        principal: Principal = Depends(require_scope("knowledge:review")),
        session: Session = Depends(get_db),
    ):
        enforce_rate_limit(request, principal)
        set_tenant_context(session, principal.tenant_id)
        pattern = session.scalar(select(KnowledgePattern).where(
            KnowledgePattern.pattern_id == pattern_id,
            KnowledgePattern.tenant_id == principal.tenant_id,
        ).with_for_update())
        if pattern is None:
            raise HTTPException(404, "knowledge_pattern_not_found")
        record = dict(pattern.pattern_data)
        record["status"] = body.decision
        record["evidence"] = list(record.get("evidence", [])) + body.evidence
        record["verification"] = list(record.get("verification", [])) + body.verification
        provenance = dict(record.get("provenance", {}))
        provenance["review"] = {
            "decision": body.decision, "note": body.reviewer_note,
            "reviewer_key_id": str(principal.key_id),
            "reviewed_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(),
        }
        record["provenance"] = provenance
        from .knowledge import PostgresKnowledgeStore
        try:
            PostgresKnowledgeStore(session, principal.tenant_id).add(record)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        record_event(
            session, principal.tenant_id, "knowledge." + body.decision,
            "knowledge_pattern", pattern_id, principal.key_id,
            {"review_note": body.reviewer_note},
        )
        session.commit()
        return {"pattern_id": pattern_id, "status": body.decision}

    @app.exception_handler(RateLimitExceeded)
    async def rate_limit_handler(request: Request, exc: RateLimitExceeded):
        return JSONResponse({"error": "rate_limit_exceeded"}, status_code=429, headers={"Retry-After": "60"})

    return app


app = create_app()
