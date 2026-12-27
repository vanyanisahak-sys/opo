# USIAR service deployment

This repository now contains a deployable API/worker topology. A successful container build or passing unit tests do not by themselves constitute an approved production deployment. Production requires dedicated credentials, TLS, separate runtime/migration database roles, external isolated sandbox workers, backups and a staging exercise.

## Local complete stack

Requirements: Docker Engine and Docker Compose v2.

1. Copy `.env.example` to `.env`.
2. Generate independent random passwords for PostgreSQL, Redis, MinIO, and the API-key pepper. Do not reuse the placeholder values.
3. Keep `.env` out of Git and restrict file permissions.
4. Start the topology:

```bash
docker compose config
docker compose up --build -d
docker compose ps
docker compose logs -f migrate api worker dispatcher
```

The stack contains PostgreSQL, Redis, MinIO, one FastAPI instance, an RQ worker, an outbox dispatcher, Alembic migrations, an OpenTelemetry Collector, and Prometheus. API port 8080, OTel receiver 4318, and Prometheus 9090 are published to loopback only. PostgreSQL, Redis, and MinIO are not published to the host. No Docker socket is mounted into any service.

The MinIO bucket is versioned. PostgreSQL and Redis use persistent volumes. The worker's project workspace is a disposable volume. The API becomes ready only when PostgreSQL, Redis, and the object store answer health checks.

## Provision a tenant and API key

After migrations and the restricted database grants have completed, provision tenants and API keys through the isolated `ops` profile. The service is not running persistently and does not share the API/worker runtime database role:

```bash
docker compose --profile ops run --rm db-admin create-tenant --name "Example team" --slug example-team
docker compose --profile ops run --rm db-admin issue-key --tenant example-team --name ci --scopes projects:write,research:write,research:read,knowledge:read,telemetry:write
```

The API key is printed once. Put it in a secret manager; it is stored server-side only as a keyed HMAC digest. Do not issue or revoke credentials through the API container's restricted database identity. The pepper must be at least 32 random bytes and must remain stable for the lifetime of keys. Rotating it requires a coordinated re-issue of keys.

## Submit a source archive and research job

Build a `.tar.gz` project archive without credentials, private keys, Git metadata, dependency caches, or build output.

```bash
curl -fsS -X POST http://127.0.0.1:8080/v1/projects \
  -H "Authorization: Bearer $USIAR_API_KEY" \
  -H "X-Project-Name: sample-service" \
  -F "upload=@sample-service.tar.gz"
```

Use the returned project UUID in a research request:

```bash
curl -fsS -X POST http://127.0.0.1:8080/v1/research-jobs \
  -H "Authorization: Bearer $USIAR_API_KEY" \
  -H "Idempotency-Key: issue-2026-0001" \
  -H "Content-Type: application/json" \
  -d '{"project_id":"PROJECT_UUID","case":{"title":"Incorrect result","expected_behavior":"The documented invariant holds","observed_behavior":"The observed output violates the invariant"}}'
```

Poll `GET /v1/research-jobs/{job_id}`. Cancel with `POST /v1/research-jobs/{job_id}/cancel`. All project/job/knowledge/audit access is tenant-scoped and backed by PostgreSQL RLS. A request cannot select an arbitrary filesystem path on the API host.

## Production configuration

Set `USIAR_ENVIRONMENT=production`. Required controls include:

- `USIAR_API_KEY_PEPPER`: 32+ random bytes from a secret manager.
- TLS PostgreSQL URL with certificate verification and a runtime role separate from the migration owner.
- TLS object-store endpoint, non-default credentials and an explicit encryption policy (`USIAR_OBJECT_STORE_SERVER_SIDE_ENCRYPTION=AES256` or an approved KMS policy).
- `USIAR_METRICS_TOKEN`: required to expose API Prometheus metrics.
- Explicit CORS origins only when a browser client needs them.
- OTLP endpoint with authenticated transport to the collector.
- Model-provider credentials supplied to workers via a secret manager. Do not pass them in job payloads.
- Backups for PostgreSQL and versioned object storage, with tested restore procedures.
- Network policies allowing API to PostgreSQL/Redis/object store; worker to same plus approved model endpoints; and no public access to data services.
- Reverse proxy or load balancer for TLS, request timeouts, connection draining and trusted client IP handling.
- Separate, isolated sandbox workers for executing untrusted code. The default service topology intentionally does not mount the Docker socket or grant the API/worker Docker daemon control. Do not enable inline Docker patch execution on a shared application host.

The compose file is a single-host reference topology, not a highly available production cluster. For production, run redundant API replicas behind a load balancer, durable PostgreSQL with PITR, Redis with persistence/HA, multi-AZ or equivalent object storage, supervised worker pools, and independent sandbox compute.

## Operations

- Apply migrations as a controlled deployment step: `alembic upgrade head`.
- Do not let API replicas auto-migrate at startup.
- Monitor API readiness, request latency, 4xx/5xx, queue age, outbox age, worker failures, job retries, provider errors, artifact upload failures and database/Redis saturation.
- Alert on unpublishing outbox rows, jobs stuck in running, repeated worker retries and storage checksum mismatch.
- Back up PostgreSQL and object storage together; project rows reference object keys and checksums.
- Retain and delete audit events, project artifacts and source contexts according to a documented data retention policy.
- Rotate API keys by issuing a replacement, moving clients, then revoking the old key. Do not rotate the API key pepper without re-issuing all keys.
- Use a staging restore and rollback drill before each production release.

## Health and metrics

- `GET /health/live`: process liveness.
- `GET /health/ready`: database, Redis and object-store dependency readiness.
- `GET /metrics`: Prometheus metrics; hidden in production unless a metrics bearer token is configured.
- OTel traces are exported over OTLP HTTP when `USIAR_OTEL_ENABLED=true`.
