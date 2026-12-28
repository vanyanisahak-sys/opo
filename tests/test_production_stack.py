from __future__ import annotations

import io
import os
import tarfile
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from pydantic import SecretStr, ValidationError
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient

from usiar.server.archive import ArchiveRejected, safe_extract_project
from usiar.server.auth import authenticate_api_key, create_tenant, issue_api_key
from usiar.server.config import Settings
from usiar.server.db import set_tenant_context
from usiar.server.models import APIKey, Project, ResearchJob, OutboxEvent, RuntimeEvent, Tenant
from usiar.server.app import create_app


class ArchiveBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.settings = Settings(environment="test")
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _archive(self, name: str, data: bytes = b"payload", type: bytes | None = None) -> Path:
        path = self.root / "source.tar.gz"
        with tarfile.open(path, "w:gz") as archive:
            item = tarfile.TarInfo(name)
            item.size = len(data)
            if type == b"symlink":
                item.type = tarfile.SYMTYPE
                item.linkname = "../../outside"
                item.size = 0
                archive.addfile(item)
            else:
                archive.addfile(item, io.BytesIO(data))
        return path

    def test_hidden_source_files_are_preserved_without_stripping_dot_prefix(self):
        archive = self._archive(".gitignore", b"*.pyc\\n")
        target = self.root / "extract"
        safe_extract_project(archive, target, self.settings)
        self.assertTrue((target / ".gitignore").is_file())
        self.assertFalse((target / "gitignore").exists())

    def test_credential_files_are_rejected(self):
        for name in (".env", ".aws/credentials", "cert/private.key", ".ssh/id_ed25519"):
            with self.subTest(name=name):
                archive = self._archive(name)
                with self.assertRaises(ArchiveRejected):
                    safe_extract_project(archive, self.root / ("bad-" + str(abs(hash(name)))), self.settings)

    def test_path_traversal_and_symlinks_are_rejected(self):
        archive = self._archive("../outside.txt")
        with self.assertRaises(ArchiveRejected):
            safe_extract_project(archive, self.root / "traversal", self.settings)
        symlink = self._archive("link", type=b"symlink")
        with self.assertRaises(ArchiveRejected):
            safe_extract_project(symlink, self.root / "symlink", self.settings)

    def test_unpacked_size_limit_is_enforced(self):
        settings = Settings(environment="test", archive_max_unpacked_bytes=4)
        archive = self._archive("large.txt", b"12345")
        with self.assertRaises(ArchiveRejected):
            safe_extract_project(archive, self.root / "large", settings)


class ProductionSettingsTests(unittest.TestCase):
    def test_job_timeout_is_bounded_in_all_environments(self):
        for timeout in (0, 86401):
            with self.subTest(timeout=timeout):
                with self.assertRaises(ValidationError):
                    Settings(environment="test", job_timeout_seconds=timeout)

    def test_production_rejects_insecure_object_store(self):
        with self.assertRaises(ValidationError):
            Settings(
                environment="production",
                api_key_pepper=SecretStr("x" * 48),
                object_store_access_key=SecretStr("prod-access"),
                object_store_secret_key=SecretStr("prod-secret"),
                object_store_secure=False,
                object_store_server_side_encryption="AES256",
            )

    def test_production_rejects_short_api_pepper(self):
        with self.assertRaises(ValidationError):
            Settings(
                environment="production",
                api_key_pepper=SecretStr("too-short"),
                object_store_access_key=SecretStr("prod-access"),
                object_store_secret_key=SecretStr("prod-secret"),
                object_store_secure=True,
                object_store_server_side_encryption="AES256",
            )


DATABASE_URL = os.getenv("USIAR_TEST_DATABASE_URL")
ADMIN_DATABASE_URL = os.getenv("USIAR_DATABASE_URL")
DISPATCHER_DATABASE_URL = os.getenv("USIAR_DISPATCHER_DATABASE_URL")
OPERATOR_DATABASE_URL = os.getenv("USIAR_OPERATOR_DATABASE_URL")


@unittest.skipUnless(DATABASE_URL, "USIAR_TEST_DATABASE_URL is required for PostgreSQL integration tests")
class PostgresTenantIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not ADMIN_DATABASE_URL or not DISPATCHER_DATABASE_URL or not OPERATOR_DATABASE_URL:
            raise unittest.SkipTest("admin, dispatcher and operator PostgreSQL URLs are required")
        cls.engine = create_engine(DATABASE_URL, pool_pre_ping=True)
        cls.factory = sessionmaker(cls.engine, expire_on_commit=False)
        cls.admin_engine = create_engine(ADMIN_DATABASE_URL, pool_pre_ping=True)
        cls.admin_factory = sessionmaker(cls.admin_engine, expire_on_commit=False)
        cls.dispatcher_engine = create_engine(DISPATCHER_DATABASE_URL, pool_pre_ping=True)
        cls.dispatcher_factory = sessionmaker(cls.dispatcher_engine, expire_on_commit=False)
        cls.operator_engine = create_engine(OPERATOR_DATABASE_URL, pool_pre_ping=True)
        cls.operator_factory = sessionmaker(cls.operator_engine, expire_on_commit=False)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()
        cls.admin_engine.dispose()
        cls.dispatcher_engine.dispose()
        cls.operator_engine.dispose()

    def _tenant(self, slug: str):
        with self.admin_factory.begin() as session:
            return create_tenant(session, "Test " + slug, slug)

    def test_operator_role_can_provision_tenant_and_key_without_bypassing_rls(self):
        settings = Settings(
            environment="test",
            database_url=OPERATOR_DATABASE_URL,
            service_name="usiar-operator",
            api_key_pepper=SecretStr("test-pepper-that-is-long-enough-to-use-48-bytes"),
        )
        with self.operator_factory.begin() as session:
            from sqlalchemy import text
            role = session.execute(text(
                "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
                "WHERE rolname = current_user"
            )).one()
            self.assertEqual(role[0], "usiar_operator")
            self.assertFalse(role[1])
            self.assertFalse(role[2])
            tenant = create_tenant(session, "Provisioned", "operator-" + uuid.uuid4().hex[:8])
            record, raw = issue_api_key(session, settings, tenant.id, "initial", ["research:read"])
            self.assertTrue(raw.startswith("usi_live_"))
            self.assertEqual(record.tenant_id, tenant.id)
        with self.operator_factory.begin() as session:
            with self.assertRaises(Exception):
                session.scalars(select(Project)).all()

    def test_api_keys_are_hashed_and_tenant_bound(self):
        settings = Settings(
            environment="test",
            api_key_pepper=SecretStr("test-pepper-that-is-long-enough-to-use-48-bytes"),
        )
        tenant = self._tenant("key-test-" + uuid.uuid4().hex[:8])
        with self.admin_factory.begin() as admin_session:
            key_record, raw_key = issue_api_key(admin_session, settings, tenant.id, "ci-test", ["research:read"])
            self.assertNotIn(raw_key.split(".")[1], key_record.secret_digest)
        with self.factory.begin() as runtime_session:
            principal = authenticate_api_key(runtime_session, settings, raw_key)
            self.assertIsNotNone(principal)
            self.assertEqual(principal.tenant_id, tenant.id)
            self.assertEqual(principal.scopes, frozenset({"research:read"}))
            self.assertIsNone(authenticate_api_key(runtime_session, settings, raw_key + "wrong"))

    def test_runtime_database_role_is_not_privileged(self):
        from sqlalchemy import text
        with self.factory() as session:
            row = session.execute(text(
                "SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user"
            )).one()
        self.assertFalse(row.rolsuper)
        self.assertFalse(row.rolbypassrls)

    def test_postgres_row_level_security_hides_other_tenant_projects(self):
        tenant_a = self._tenant("rls-a-" + uuid.uuid4().hex[:8])
        tenant_b = self._tenant("rls-b-" + uuid.uuid4().hex[:8])
        project_id = uuid.uuid4()
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_a.id)
            session.add(Project(
                id=project_id, tenant_id=tenant_a.id, name="private",
                artifact_key=f"tenants/{tenant_a.id}/projects/{project_id}/source.tar.gz",
                artifact_sha256="a" * 64, artifact_size=10, status="ready",
            ))
        from sqlalchemy import text
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_b.id)
            current_tenant = session.execute(text(
                "SELECT current_setting('usiar.tenant_id', true)"
            )).scalar_one()
            self.assertEqual(current_tenant, str(tenant_b.id))
            self.assertIsNone(session.scalar(select(Project).where(Project.id == project_id)))
            self.assertIsNone(session.scalar(select(Tenant).where(Tenant.id == tenant_a.id)))
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_a.id)
            self.assertIsNotNone(session.scalar(select(Project).where(Project.id == project_id)))

    def test_telemetry_ingestion_is_idempotent_redacted_and_tenant_scoped(self):
        settings = Settings(
            environment="test",
            database_url=DATABASE_URL,
            redis_url=os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"),
            api_key_pepper=SecretStr("test-pepper-that-is-long-enough-to-use-48-bytes"),
        )
        tenant_a = self._tenant("telemetry-a-" + uuid.uuid4().hex[:8])
        tenant_b = self._tenant("telemetry-b-" + uuid.uuid4().hex[:8])
        with self.admin_factory.begin() as session:
            _, key_a = issue_api_key(session, settings, tenant_a.id, "telemetry", ["telemetry:write"])
            _, key_b = issue_api_key(session, settings, tenant_b.id, "telemetry", ["telemetry:write"])
        payload = {
            "events": [{
                "event_id": "stable-event-001",
                "service_name": "checkout",
                "event_type": "exception",
                "severity": "error",
                "message": "database transaction failed",
                "attributes": {"API_TOKEN": "this-is-a-secret-token-value", "retry": 2},
            }]
        }
        app = create_app(settings)
        with TestClient(app) as client:
            headers_a = {"Authorization": f"Bearer {key_a}"}
            first = client.post("/v1/telemetry/events", headers=headers_a, json=payload)
            self.assertEqual(first.status_code, 202, first.text)
            self.assertEqual(first.json(), {"accepted": 1, "duplicates": 0})
            second = client.post("/v1/telemetry/events", headers=headers_a, json=payload)
            self.assertEqual(second.status_code, 202, second.text)
            self.assertEqual(second.json(), {"accepted": 0, "duplicates": 1})
            denied = client.post(
                "/v1/telemetry/events",
                headers={"Authorization": f"Bearer {key_b}"},
                json=payload,
            )
            self.assertEqual(denied.status_code, 202, denied.text)
            self.assertEqual(denied.json()["accepted"], 1)
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_a.id)
            events_a = session.scalars(select(RuntimeEvent)).all()
            self.assertEqual(len(events_a), 1)
            self.assertEqual(events_a[0].attributes["API_TOKEN"], "[REDACTED]")
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_b.id)
            events_b = session.scalars(select(RuntimeEvent)).all()
            self.assertEqual(len(events_b), 1)
            self.assertEqual(events_b[0].tenant_id, tenant_b.id)

    def test_runtime_role_can_insert_tenant_scoped_outbox_event(self):
        tenant_a = self._tenant("outbox-rls-" + uuid.uuid4().hex[:8])
        tenant_b = self._tenant("outbox-hidden-" + uuid.uuid4().hex[:8])
        payload_a = {"job_id": str(uuid.uuid4()), "tenant_id": str(tenant_a.id)}
        payload_b = {"job_id": str(uuid.uuid4()), "tenant_id": str(tenant_b.id)}
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_a.id)
            from sqlalchemy import text
            identity = session.execute(text(
                "SELECT current_user, current_setting('usiar.tenant_id', true), "
                "(CAST(:payload AS jsonb)->>'tenant_id')"
            ), {"payload": __import__("json").dumps(payload_a)}).one()
            self.assertEqual(identity[0], "usiar_app")
            self.assertEqual(identity[1], str(tenant_a.id))
            self.assertEqual(identity[2], str(tenant_a.id))

            diagnostics = session.execute(text(
                "SELECT "
                "has_table_privilege(current_user, 'outbox_events', 'INSERT'), "
                "has_column_privilege(current_user, 'outbox_events', 'tenant_id', 'SELECT'), "
                "has_column_privilege(current_user, 'outbox_events', 'created_at', 'SELECT'), "
                "has_column_privilege(current_user, 'outbox_events', 'payload', 'SELECT'), "
                "CAST(:tenant_id AS uuid) = NULLIF(current_setting('usiar.tenant_id', true), '')::uuid, "
                "(SELECT string_agg(policyname || ':' || cmd || ':' || array_to_string(roles, ','), '|') "
                " FROM pg_policies WHERE tablename = 'outbox_events')"
            ), {"tenant_id": str(tenant_a.id)}).one()
            self.assertTrue(diagnostics[0], f"INSERT privilege missing: {diagnostics}")
            self.assertTrue(diagnostics[1], f"tenant_id column SELECT privilege missing: {diagnostics}")
            self.assertTrue(diagnostics[2], f"created_at column SELECT privilege missing: {diagnostics}")
            self.assertFalse(diagnostics[3], f"application role must not read outbox payload: {diagnostics}")
            self.assertTrue(diagnostics[4], f"outbox WITH CHECK expression does not match tenant context: {diagnostics}")
            self.assertIn("application_outbox_insert:INSERT:usiar_app", diagnostics[5] or "", f"outbox INSERT policy missing: {diagnostics}")
            self.assertIn("application_outbox_select:SELECT:usiar_app", diagnostics[5] or "", f"outbox SELECT policy missing: {diagnostics}")

            event_a = OutboxEvent(
                tenant_id=tenant_a.id,
                topic="test.rls",
                aggregate_id=uuid.uuid4(),
                payload=payload_a,
            )
            session.add(event_a)
            session.flush()
            self.assertIsNotNone(event_a.id)

            # The app role may create another tenant's event only after its
            # transaction-local tenant context is switched. Returning to A
            # must make B's metadata invisible.
            set_tenant_context(session, tenant_b.id)
            session.add(OutboxEvent(
                tenant_id=tenant_b.id,
                topic="test.other-tenant",
                aggregate_id=uuid.uuid4(),
                payload=payload_b,
            ))
            session.flush()

            set_tenant_context(session, tenant_a.id)
            visible = session.execute(
                select(OutboxEvent.tenant_id, OutboxEvent.created_at)
            ).all()
            self.assertEqual([row.tenant_id for row in visible], [tenant_a.id])

    def test_outbox_rls_rejects_cross_tenant_insert(self):
        tenant_a = self._tenant("outbox-a-" + uuid.uuid4().hex[:8])
        tenant_b = self._tenant("outbox-b-" + uuid.uuid4().hex[:8])
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_a.id)
            session.add(OutboxEvent(
                tenant_id=tenant_b.id,
                topic="test.cross-tenant",
                aggregate_id=uuid.uuid4(),
                payload={"tenant_id": str(tenant_b.id)},
            ))
            with self.assertRaises(Exception):
                session.flush()
            session.rollback()



    def test_worker_checkpoints_persist_heartbeat_and_observe_tenant_cancellation(self):
        from usiar.server.worker import (
            _check_job_cancelled,
            _persist_job_checkpoint,
        )
        from usiar.engine import ResearchCancelled

        tenant = self._tenant("checkpoint-" + uuid.uuid4().hex[:8])
        job_id = uuid.uuid4()
        with self.factory.begin() as session:
            set_tenant_context(session, tenant.id)
            session.add(ResearchJob(
                id=job_id,
                tenant_id=tenant.id,
                status="running",
                payload={"case": {"title": "checkpoint test"}},
            ))

        _persist_job_checkpoint(self.factory, tenant.id, job_id, "discovery")
        self.assertFalse(_check_job_cancelled(self.factory, tenant.id, job_id))
        with self.factory.begin() as session:
            set_tenant_context(session, tenant.id)
            job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
            self.assertEqual(job.checkpoint["stage"], "discovery")
            self.assertEqual(job.checkpoint["progress_percent"], 30)
            self.assertIsNotNone(job.heartbeat_at)

        with self.factory.begin() as session:
            set_tenant_context(session, tenant.id)
            job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_id).with_for_update())
            job.cancel_requested = True

        self.assertTrue(_check_job_cancelled(self.factory, tenant.id, job_id))
        with self.assertRaises(ResearchCancelled):
            _persist_job_checkpoint(self.factory, tenant.id, job_id, "skeptical_review")


    def test_queued_job_cancellation_is_terminal_and_progress_visible(self):
        from sqlalchemy import func, update

        settings = Settings(
            environment="test",
            database_url=DATABASE_URL,
            redis_url=os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"),
            api_key_pepper=SecretStr("test-pepper-that-is-long-enough-to-use-48-bytes"),
        )
        tenant = self._tenant("cancel-queued-" + uuid.uuid4().hex[:8])
        with self.admin_factory.begin() as session:
            _, raw_key = issue_api_key(
                session, settings, tenant.id, "cancel-test",
                ["research:write", "research:read"],
            )

        job_id = None
        app = create_app(settings)
        try:
            with TestClient(app) as client:
                headers = {"Authorization": f"Bearer {raw_key}"}
                submitted = client.post(
                    "/v1/research-jobs",
                    headers=headers,
                    json={"case": {"title": "Cancel queued job"}},
                )
                self.assertEqual(submitted.status_code, 202, submitted.text)
                job_id = uuid.UUID(submitted.json()["id"])
                self.assertEqual(submitted.json()["checkpoint"]["stage"], "queued")
                cancelled = client.post(f"/v1/research-jobs/{job_id}/cancel", headers=headers)
                self.assertEqual(cancelled.status_code, 200, cancelled.text)
                self.assertEqual(cancelled.json()["status"], "cancelled")
                self.assertEqual(cancelled.json()["checkpoint"]["stage"], "cancelled")
                fetched = client.get(f"/v1/research-jobs/{job_id}", headers=headers)
                self.assertEqual(fetched.status_code, 200, fetched.text)
                self.assertEqual(fetched.json()["status"], "cancelled")
                self.assertEqual(fetched.json()["checkpoint"]["progress_percent"], 100)

            with self.factory.begin() as session:
                set_tenant_context(session, tenant.id)
                job = session.scalar(select(ResearchJob).where(ResearchJob.id == job_id))
                self.assertEqual(job.status, "cancelled")
                self.assertFalse(job.cancel_requested)
        finally:
            # Prevent this cancelled job's outbox record from leaking into the
            # next integration test, even when an assertion above fails.
            if job_id is not None:
                with self.dispatcher_factory.begin() as session:
                    session.execute(
                        update(OutboxEvent)
                        .where(OutboxEvent.aggregate_id == job_id)
                        .values(published_at=func.now())
                    )


    def test_research_submission_is_idempotent_and_tenant_scoped(self):
        settings = Settings(
            environment="test",
            database_url=DATABASE_URL,
            redis_url=os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"),
            object_store_endpoint="http://localhost:9000",
            object_store_bucket="usiar-tests",
            object_store_access_key=SecretStr("test-access"),
            object_store_secret_key=SecretStr("test-secret"),
            api_key_pepper=SecretStr("test-pepper-that-is-long-enough-to-use-48-bytes"),
        )
        tenant_a = self._tenant("api-a-" + uuid.uuid4().hex[:8])
        tenant_b = self._tenant("api-b-" + uuid.uuid4().hex[:8])
        with self.admin_factory.begin() as session:
            _, key_a = issue_api_key(session, settings, tenant_a.id, "tenant-a", ["research:write", "research:read"])
            _, key_b = issue_api_key(session, settings, tenant_b.id, "tenant-b", ["research:read"])
        app = create_app(settings)
        with TestClient(app) as client:
            headers = {"Authorization": f"Bearer {key_a}", "Idempotency-Key": "integration-case-0001"}
            response = client.post("/v1/research-jobs", headers=headers, json={"case": {"title": "Unknown behavior"}})
            self.assertEqual(response.status_code, 202, response.text)
            first = response.json()
            again = client.post("/v1/research-jobs", headers=headers, json={"case": {"title": "Unknown behavior"}})
            self.assertEqual(again.status_code, 202, again.text)
            self.assertEqual(again.json()["id"], first["id"])
            forbidden = client.get(f"/v1/research-jobs/{first['id']}", headers={"Authorization": f"Bearer {key_b}"})
            self.assertEqual(forbidden.status_code, 404)
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_a.id)
            self.assertEqual(session.scalar(select(ResearchJob).where(ResearchJob.id == uuid.UUID(first["id"]))).status, "queued")
        from redis import Redis
        from rq import Queue
        from usiar.server.outbox import dispatch_once
        redis_client = Redis.from_url(os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"))
        queue = Queue("usiar:research", connection=redis_client)
        try:
            published = dispatch_once(self.dispatcher_factory, redis_client, settings)
            self.assertEqual(published, 1)
            queued = queue.fetch_job("usiar-" + first["id"])
            self.assertIsNotNone(queued)
            self.assertEqual(queued.func_name, "usiar.server.worker.process_research_job")
            self.assertEqual(queued.args[0], first["id"])
            self.assertEqual(queued.args[1], str(tenant_a.id))
            self.assertEqual(dispatch_once(self.dispatcher_factory, redis_client, settings), 0)
            from rq import SimpleWorker
            from unittest.mock import patch as env_patch
            with env_patch.dict(os.environ, {
                "USIAR_DATABASE_URL": DATABASE_URL,
                "USIAR_REDIS_URL": os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"),
                "USIAR_ENVIRONMENT": "test",
            }):
                worker = SimpleWorker([queue], connection=redis_client)
                worker.work(burst=True, logging_level="WARNING")
            with self.factory.begin() as session:
                set_tenant_context(session, tenant_a.id)
                completed = session.scalar(select(ResearchJob).where(ResearchJob.id == uuid.UUID(first["id"])))
                self.assertEqual(completed.status, "completed")
                self.assertEqual(completed.result["status"], "needs_model_or_more_evidence")
        finally:
            queue.empty()
            redis_client.close()
        with self.dispatcher_factory() as session:
            self.assertEqual(len(session.scalars(select(OutboxEvent).where(OutboxEvent.aggregate_id == uuid.UUID(first["id"]))).all()), 1)

    def test_dispatcher_uses_outbox_tenant_column_and_rejects_payload_mismatch(self):
        tenant_a = self._tenant("outbox-source-a-" + uuid.uuid4().hex[:8])
        tenant_b = self._tenant("outbox-source-b-" + uuid.uuid4().hex[:8])
        aggregate_id = uuid.uuid4()
        with self.factory.begin() as session:
            set_tenant_context(session, tenant_a.id)
            session.add(OutboxEvent(
                tenant_id=tenant_a.id,
                topic="research.requested",
                aggregate_id=aggregate_id,
                payload={"job_id": str(aggregate_id), "tenant_id": str(tenant_b.id)},
            ))
        from redis import Redis
        from rq import Queue
        from usiar.server.outbox import dispatch_once
        redis_client = Redis.from_url(os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"))
        queue = Queue("usiar:research", connection=redis_client)
        job_id = "usiar-" + str(aggregate_id)
        try:
            settings = Settings(environment="test")
            self.assertEqual(dispatch_once(self.dispatcher_factory, redis_client, settings), 0)
            self.assertIsNone(queue.fetch_job(job_id))
            with self.dispatcher_factory() as session:
                event = session.scalar(select(OutboxEvent).where(OutboxEvent.aggregate_id == aggregate_id))
                self.assertIsNone(event.published_at)
                self.assertEqual(event.last_error, "permanent:tenant_payload_mismatch")
                attempts = event.attempts
            self.assertEqual(dispatch_once(self.dispatcher_factory, redis_client, settings), 0)
            with self.dispatcher_factory() as session:
                event = session.scalar(select(OutboxEvent).where(OutboxEvent.aggregate_id == aggregate_id))
                self.assertEqual(event.attempts, attempts)
        finally:
            queue.empty()
            redis_client.close()

    def test_outbox_metrics_report_pending_age_and_quarantined_events(self):
        from datetime import datetime, timedelta, timezone
        from redis import Redis
        from usiar.server.observability import (
            OUTBOX_OLDEST_PENDING_AGE,
            OUTBOX_PENDING_EVENTS,
            OUTBOX_QUARANTINED_EVENTS,
        )
        from usiar.server.outbox import dispatch_once

        tenant = self._tenant("outbox-metrics-" + uuid.uuid4().hex[:8])
        event_id = uuid.uuid4()
        now = datetime.now(timezone.utc)
        with self.admin_factory.begin() as session:
            session.add(OutboxEvent(
                id=event_id,
                tenant_id=tenant.id,
                topic="unsupported.metrics.test",
                aggregate_id=uuid.uuid4(),
                payload={"tenant_id": str(tenant.id)},
                created_at=now - timedelta(minutes=10),
            ))

        redis_client = Redis.from_url(os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"))
        settings = Settings(environment="test")
        try:
            dispatch_once(self.dispatcher_factory, redis_client, settings, batch_size=10000)
            pending_after_dispatch = OUTBOX_PENDING_EVENTS._value.get()
            self.assertGreaterEqual(pending_after_dispatch, 1)
            self.assertGreaterEqual(OUTBOX_OLDEST_PENDING_AGE._value.get(), 590)

            # The first scrape is taken before this permanent event is moved
            # to quarantine. A second dispatcher pass must report it separately.
            dispatch_once(self.dispatcher_factory, redis_client, settings, batch_size=10000)
            self.assertEqual(OUTBOX_PENDING_EVENTS._value.get(), 0)
            self.assertGreaterEqual(OUTBOX_QUARANTINED_EVENTS._value.get(), 1)

            with self.dispatcher_factory() as session:
                event = session.scalar(select(OutboxEvent).where(OutboxEvent.id == event_id))
                self.assertIsNone(event.published_at)
                self.assertEqual(event.last_error, "permanent:unsupported_topic")
        finally:
            redis_client.close()
            with self.admin_factory.begin() as session:
                event = session.get(OutboxEvent, event_id)
                if event is not None:
                    session.delete(event)

    def test_api_rejects_patch_verification_without_remote_sandbox(self):
        settings = Settings(
            environment="test",
            database_url=DATABASE_URL,
            redis_url=os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"),
            object_store_endpoint="http://localhost:9090",
            object_store_bucket="usiar-tests",
            object_store_access_key=SecretStr("foo"),
            object_store_secret_key=SecretStr("bar"),
            api_key_pepper=SecretStr("test-pepper-that-is-long-enough-to-use-48-bytes"),
        )
        tenant = self._tenant("sandbox-disabled-" + uuid.uuid4().hex[:8])
        with self.admin_factory.begin() as session:
            _, raw_key = issue_api_key(session, settings, tenant.id, "sandbox-test", ["research:write"])
        app = create_app(settings)
        with TestClient(app) as client:
            response = client.post(
                "/v1/research-jobs",
                headers={"Authorization": f"Bearer {raw_key}"},
                json={
                    "case": {"title": "Verify patch safely"},
                    "verification_image": "python:3.13-slim@sha256:" + "a" * 64,
                    "verification_command": ["pytest", "-q"],
                },
            )
            self.assertEqual(response.status_code, 501)
            self.assertEqual(response.json().get("detail"), "remote_sandbox_runner_not_implemented")
        with self.factory.begin() as session:
            set_tenant_context(session, tenant.id)
            self.assertEqual(session.scalar(select(ResearchJob.id).where(ResearchJob.tenant_id == tenant.id).limit(1)), None)

    def test_project_upload_stores_verified_archive_in_object_storage(self):
        settings = Settings(
            environment="test",
            database_url=DATABASE_URL,
            redis_url=os.getenv("USIAR_REDIS_URL", "redis://localhost:6379/0"),
            object_store_endpoint="http://localhost:9090",
            object_store_region="us-east-1",
            object_store_bucket="usiar-tests",
            object_store_access_key=SecretStr("foo"),
            object_store_secret_key=SecretStr("bar"),
            object_store_secure=False,
            api_key_pepper=SecretStr("test-pepper-that-is-long-enough-to-use-48-bytes"),
        )
        tenant = self._tenant("upload-" + uuid.uuid4().hex[:8])
        with self.admin_factory.begin() as session:
            _, raw_key = issue_api_key(
                session, settings, tenant.id, "project-uploader",
                ["projects:read", "projects:write"],
            )
        source_bytes = b"# Sample project\nprint('hello from USIAR upload test')\n"
        archive = io.BytesIO()
        with tarfile.open(fileobj=archive, mode="w:gz") as tar:
            item = tarfile.TarInfo("README.md")
            item.size = len(source_bytes)
            tar.addfile(item, io.BytesIO(source_bytes))
        archive.seek(0)

        app = create_app(settings)
        with TestClient(app) as client:
            headers = {
                "Authorization": f"Bearer {raw_key}",
                "X-Project-Name": "integration-upload",
            }
            response = client.post(
                "/v1/projects",
                headers=headers,
                files={"upload": ("source.tar.gz", archive.getvalue(), "application/gzip")},
            )
            self.assertEqual(response.status_code, 201, response.text)
            project_data = response.json()
            self.assertEqual(project_data["artifact_sha256"], __import__("hashlib").sha256(archive.getvalue()).hexdigest())
            read_back = client.get(
                f"/v1/projects/{project_data['id']}",
                headers={"Authorization": f"Bearer {raw_key}"},
            )
            self.assertEqual(read_back.status_code, 200, read_back.text)
            self.assertEqual(read_back.json()["id"], project_data["id"])

        with self.factory.begin() as session:
            set_tenant_context(session, tenant.id)
            project = session.scalar(select(Project).where(Project.id == uuid.UUID(project_data["id"])))
            self.assertIsNotNone(project)
            object_key = project.artifact_key
        from boto3 import client as boto3_client
        storage = boto3_client(
            "s3", endpoint_url="http://localhost:9090", region_name="us-east-1",
            aws_access_key_id="foo", aws_secret_access_key="bar",
        )
        stored = storage.head_object(Bucket="usiar-tests", Key=object_key)
        self.assertEqual(stored["Metadata"]["sha256"], project_data["artifact_sha256"])
        self.assertEqual(stored["ContentLength"], len(archive.getvalue()))



if __name__ == "__main__":
    unittest.main()
