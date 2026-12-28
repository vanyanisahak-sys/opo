# USIAR production operations runbook

This runbook applies to the API, PostgreSQL, Redis/RQ dispatcher, research workers, object storage and OpenTelemetry stack. It assumes separate API, dispatcher, operator and migration database roles. Never resolve an incident by disabling PostgreSQL RLS or granting BYPASSRLS to an application role.

## Incident triage

1. Find the API request ID, research job ID, tenant ID and (when present) trace ID.
2. Use Grafana to correlate the Prometheus alert, Tempo trace and Loki logs. Do not copy raw customer source code, API-key values or artifact contents into incident tickets.
3. Check API/worker/dispatcher pod readiness and restart counts.
4. Check PostgreSQL, Redis and object-store health independently.
5. Preserve job state, error_code, outbox last_error, database logs and trace context before retrying.
6. Retry only after correcting the underlying dependency or configuration issue; idempotency keys and deterministic RQ IDs make retries safe.

## API high 5xx rate

Alert: USIARAPIHigh5xxRate

Check:
- usiar_http_requests_total grouped by route and status.
- usiar_http_request_duration_seconds and dependency spans.
- API pod restart/OOM events and deployment revision.
- PostgreSQL pool exhaustion, Redis rate-limit connectivity and S3 health.

Typical causes include invalid runtime configuration, an expired database credential, missing RLS context, object-store TLS or key errors, and downstream rate limiting.

Do not increase timeouts before identifying which dependency is slow. If a deployment introduced the error, roll back to the last verified image digest and Helm chart revision.

## API p95 latency

Alert: USIARAPIP95LatencyHigh

Inspect Tempo traces for the slow dependency span. Compare API p95 with PostgreSQL query latency, Redis rate-limiter latency, object-store upload/download time and queue submission time. Check CPU throttling and database connection pool saturation. API request handling should enqueue research, not perform long research synchronously.

## Research job failures

Alert: USIARResearchJobsFailing

Inspect the research_jobs row for status, attempts and error_code, then correlate worker logs by job_id and trace ID. Typical categories:

- Provider/network: validate endpoint reachability, rate limits and model-role configuration.
- Project artifact: verify the uploaded SHA-256, object-store availability, archive limits and disk space.
- Sandbox: check digest-pinned image availability, container runtime, cleanup state and resource limits.
- Knowledge/database: verify tenant context, grants and schema migration version.

Failed jobs are not automatically safe to retry if the error is deterministic (invalid archive, unsupported image, malformed provider response). Fix the cause first.

## Worker rollout and drain

The worker Deployment sets `terminationGracePeriodSeconds` to `jobTimeoutSeconds + 60`. Keep `jobTimeoutSeconds` as the single shared chart value: both dispatcher and worker receive the same environment setting, so RQ job timeout and Kubernetes drain window stay aligned. RQ treats `SIGTERM` as a warm shutdown and waits for the active task; a second termination signal can force-kill the workhorse. See the [RQ worker shutdown documentation](https://python-rq.org/docs/workers/#taking-down-workers). A rollout can therefore wait up to the configured job timeout for a busy worker to finish. Do not lower the worker grace period to the generic API/dispatcher value. If a worker is force-killed, inspect its RQ execution and the corresponding `research_jobs` heartbeat/status before any manual retry to avoid duplicate execution.

## Outbox dispatch failures

Alert: USIAROutboxDispatchFailures

Inspect outbox_events.attempts, last_error, tenant_id, topic and aggregate_id using the dispatcher role. Check Redis connectivity and queue health. The API role intentionally cannot read outbox payloads; do not grant it table-wide SELECT. The dispatcher is the only service that reads and acknowledges outbox events.

A duplicate RQ job ID is expected during dispatcher retry after a crash between Redis enqueue and PostgreSQL acknowledgement. The dispatcher must treat a known existing job as an idempotent success. Unexpected topic names or tenant/payload mismatches should be quarantined and investigated, not silently published.

## Outbox backlog

Alerts: USIAROutboxBacklogHigh, USIAROutboxOldestPendingAgeHigh

Inspect `usiar_outbox_pending_events` and `usiar_outbox_oldest_pending_age_seconds` on the dispatcher metrics endpoint. A rising count with an increasing oldest-event age indicates committed work is not being published promptly. Check dispatcher pod readiness/restarts, PostgreSQL connectivity and lock contention, Redis availability, and enqueue latency. Do not delete pending outbox rows to clear a backlog; repair the dependency and allow deterministic dispatch retries to drain it.


## Outbox quarantined events

Alert: USIAROutboxQuarantinedEvents

The `usiar_outbox_quarantined_events` gauge counts unpublished events whose `last_error` begins with `permanent:`. Inspect the affected event's topic, tenant_id, aggregate_id and sanitized error reason using the dispatcher role. Compare the immutable event tenant column with the referenced research job. Correct the producer/schema mismatch and use a reviewed operator procedure to replay only the intended event; do not bulk-clear quarantine markers.

## Tenant isolation / RLS failures

Do not disable RLS, remove FORCE ROW LEVEL SECURITY, or grant BYPASSRLS to application roles.

Verify:
1. The connection is using the expected role (usiar_app, usiar_dispatcher, or usiar_operator).
2. The request/worker transaction called set_tenant_context with the authenticated tenant.
3. The current transaction still owns the SET LOCAL / set_config tenant context immediately before the statement.
4. The row tenant_id matches the current tenant context.
5. The expected migration and narrow column grants are applied.

Use the PostgreSQL integration tests and controlled CI database to reproduce policy changes before production rollout.

## Runtime telemetry and privacy

The telemetry API redacts common credential patterns and limits event size/count. This is best-effort redaction, not a guarantee that every custom secret format is removed. Configure retention and access controls in Loki/Tempo/Prometheus, restrict Grafana access, and avoid exporting raw source content or payloads as metric labels. Use opaque IDs and trace references.

## Backups, restore and rollback

- PostgreSQL: encrypted backups and point-in-time recovery. Perform full restore drills, including RLS policies, roles, grants and Alembic revision state.
- Redis: configure persistence/HA for the queue. Treat PostgreSQL outbox as the durable source; verify re-dispatch after Redis loss.
- Object store: versioning, encryption, lifecycle rules and periodic artifact checksum/restore tests.
- Helm: record the release revision and immutable OCI image digest. Roll back the chart and image as a pair; never roll back the database schema blindly. Use forward-only migrations or a reviewed database recovery plan.
- Release: verify the Cosign image signature and SLSA provenance before deployment. The signed digest must exactly match the Helm image.digest value.

## Escalation evidence bundle

Preserve: deployment/chart revision, image digest, CI run, relevant alert, trace IDs, request/job IDs, tenant pseudonym, sanitized logs, PostgreSQL migration version, outbox metadata and dependency health. Exclude plaintext API keys, provider keys, uploaded archives and raw customer source.
