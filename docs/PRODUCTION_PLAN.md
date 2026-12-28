# USIAR production-readiness plan

This plan separates repository work that can be implemented and verified in CI from environment-specific acceptance work that requires an actual production platform. A green CI run is necessary, but it is not proof of a live production deployment.

## Current baseline

The main branch includes a working research engine and a multi-tenant service foundation:

- FastAPI API with scoped API keys, per-tenant PostgreSQL RLS, audit records and Redis-backed rate limits.
- Tenant-scoped project upload, archive validation, object storage, telemetry ingestion and research job retrieval/cancellation requests.
- PostgreSQL transactional outbox and Redis/RQ dispatcher/worker.
- Docker Compose development topology and a Kubernetes Helm chart using external PostgreSQL, Redis and S3-compatible storage.
- OpenTelemetry traces/logs, Prometheus metrics and local Grafana/Loki/Tempo components.
- CI matrix on Python 3.11–3.13, PostgreSQL integration tests, Compose configuration checks and Helm lint/render.
- Signed multi-platform container workflow with Trivy, SBOM and provenance.

The current mainline includes durable research-job checkpoints, heartbeat timestamps, progress reporting and cooperative cancellation. This branch layers the production hardening below on top of those changes. Its final commit must pass the full CI matrix before merge. Version-tag release and live environment qualification remain separate acceptance gates.

## Workstream A — security and tenant isolation (P0)

### Implement in repository

- [x] Keep separate non-superuser, non-BYPASSRLS migration, API, dispatcher and operator database roles.
- [x] Enforce RLS on tenant-owned application tables and restrict outbox payload access.
- [x] Require authenticated TLS Redis URLs for production.
- [x] Reject Redis URLs that explicitly disable certificate or hostname verification.
- [x] Parse PostgreSQL connection parameters and require exactly one sslmode=verify-full; reject duplicate/downgraded SSL parameters.
- [x] Dispatch jobs using the outbox_events.tenant_id column, not a tenant ID copied from JSON.
- [x] Quarantine permanent outbox validation failures so a malformed event is not selected forever.
- [x] Add regression tests for tenant/payload mismatch, permanent outbox quarantine and retry behavior.
- [x] Run tenant-scoped S3 archive upload, SHA-256 metadata and API read-back integration tests against S3Mock on all supported Python versions.
- [x] Verify metrics scrape authentication in the ServiceMonitor and alert configuration.
- [x] Keep hosted patch verification disabled until a remote isolated sandbox exists; reject unsupported requests rather than returning misleading results.

### Acceptance

- PostgreSQL integration proves an API role cannot read outbox payloads or another tenant's rows.
- Dispatcher consumes only events whose immutable tenant column matches any compatibility tenant metadata.
- Permanent poison events are quarantined and do not starve later events; transient Redis failures remain retryable.
- TLS downgrade tests fail closed.
- CI remains green on Python 3.11, 3.12 and 3.13.

## Workstream B — immutable release and rollout (P0)

### Implement in repository

- [x] Build multi-platform OCI image and scan source/image with Trivy.
- [x] Emit SBOM and build provenance; sign the exact OCI digest using Cosign keyless identity.
- [x] Verify Cosign signature and SLSA provenance before the versioned Helm chart is packaged/published.
- [x] Write the exact image digest from the build job into the packaged chart values.
- [x] Make Helm prefer repository@sha256:... when image.digest is populated and reject malformed digests.
- [x] Test digest rendering, invalid digest rejection and release-package generation in CI.
- [ ] Exercise a version-tag release and verify the published chart in the target OCI registry.
- [ ] Record the chart version, image digest, signature identity, provenance and SBOM in the first version-tag release notes.

### Acceptance

A versioned chart is published only after the exact image digest has passed source/image scanning, has a valid Cosign signature and provenance attestation, and is embedded in every rendered workload image reference. Mutable tags are not accepted as the production deployment identity.

## Workstream C — observability and operations (P1)

### Implement in repository

- [x] Request IDs, structured logs, traces and Prometheus metrics for API, workers and dispatcher.
- [x] Configure ServiceMonitor API scrape with a bearer token stored in the Kubernetes Secret.
- [x] Add optional PrometheusRule alerts for API 5xx/p95 latency, worker failure/duration and outbox failures.
- [x] Maintain an incident runbook for API, worker, outbox, RLS, Redis, telemetry and artifact-store failures.
- [x] Document that alerts are only active when the Prometheus Operator CRDs and selectors are configured.

### Acceptance

Helm renders valid ServiceMonitor and PrometheusRule resources. The API metrics endpoint remains protected, Prometheus can scrape it with the configured Secret, and alerts map to actionable runbook sections.

## Workstream D — sandbox isolation (P0 before hostile repository execution)

### Implement in repository

- [x] Local CLI Docker sandbox uses a digest-pinned image, a disposable copy, no network, non-root UID, dropped capabilities, resource limits and timeout cleanup.
- [x] Reject unsafe unified-diff paths and credential targets before applying a patch to a disposable copy.
- [x] Fail hosted API requests closed while no remote sandbox provider is configured.
- [x] Fail old queued jobs requesting unsupported sandbox execution rather than marking them as verified.
- [ ] Design and implement a separate remote sandbox service using disposable VM/microVM isolation (for example Firecracker, Kata Containers or a dedicated cloud sandbox), signed job envelopes, strict per-job resource/network policy, cancellation and verified cleanup.
- [ ] Move model-proposed patch application into that isolated service; keep the control-plane worker unable to execute untrusted repository code.
- [ ] Add hostile-fixture tests for process escape attempts, path traversal, resource exhaustion, timeout cleanup and orphaned workload reconciliation.

### Acceptance

The hosted worker never mounts the Docker socket or executes untrusted project code on the control-plane node. A candidate is not labelled verified unless a remote sandbox ran the specified tests and its evidence bundle is traceable to the exact project artifact and patch digest.

## Workstream E — recovery and scale (P1)

### Implement in repository

- [ ] Add explicit readiness/health and queue-backlog metrics for every dependency and service role.
- [x] Persist tenant-scoped stage checkpoints, progress and heartbeat timestamps for research jobs.
- [x] Expose tenant-scoped progress and support queued/active cooperative cancellation, including cancellation during local Docker verification.
- [x] Configure the worker pod's SIGTERM warm-shutdown window to exceed the shared RQ job timeout by 60 seconds.
- [ ] Add stale in-flight job recovery and lease reconciliation for jobs killed by OOM, node loss or expired grace periods.
- [x] Add outbox backlog count, oldest pending event age and quarantined-event gauges with Prometheus alerts.
- [ ] Add idempotent artifact garbage collection and tenant deletion lifecycle.
- [ ] Add database migration compatibility tests for upgrades from every supported revision.
- [ ] Add backup/restore automation and test fixtures for PostgreSQL, Redis and object storage.
- [ ] Add load tests for concurrent uploads, tenant isolation under load, queue throughput, rate limiting and provider timeouts.
- [ ] Add chaos/failure tests for Redis loss, worker restart, object-store interruption and database failover.

### Acceptance

A restore drill recreates database roles, schema, tenant data, pending queue work and referenced artifacts without cross-tenant exposure or silent job loss. Load and chaos results are recorded against explicit service-level objectives.

## Workstream F — general-purpose software intelligence (P2)

The research core is not yet a universal software-understanding system. The following components remain planned:

- [ ] Multi-language structural graph adapters using Tree-sitter and SCIP.
- [ ] Call/data-flow and code-property graph analysis using Joern/CodeQL.
- [ ] Runtime event/trace correlation with repository symbol maps and versioned deployments.
- [ ] Contract and invariant extraction from tests, schemas, API specs, migrations and business requirements.
- [ ] Hybrid BM25/vector/graph retrieval with source provenance and temporal validity.
- [ ] Cross-language mechanism generalization and analogical solution transfer.
- [ ] Controlled fuzzing, property-based testing, delta debugging and SMT/CEGIS loops.
- [ ] Counterexample store and independent patch verifiers.
- [ ] Provider routing, per-tenant cost budgets, rate caps and model evaluations.
- [ ] Public benchmark and regression suite covering multiple languages, bug classes and non-bug behavior deviations.

### Acceptance

Each integration must have a reproducible adapter test, version/license metadata, source/evidence provenance and failure behavior. No model output is promoted to verified knowledge without independent passing verification.

## Remaining production qualification after this branch\n\nThe code-side controls listed above are implemented on this branch. The remaining repository milestone is to pass the complete CI matrix on its final commit, merge the reviewed branch, create a version tag, and verify that the signed multi-arch image and digest-pinned Helm chart are published. Remote microVM execution and load/restore drills are still not implemented or qualified.\n\n## External production prerequisites

These cannot be fabricated by repository changes. A production owner must provision and approve:

1. HA PostgreSQL with TLS/CA verification, backups and point-in-time recovery.
2. Authenticated TLS Redis with persistence and a tested failover policy.
3. HTTPS S3-compatible storage with versioning, encryption, least-privilege credentials and restore tests.
4. A secret manager and Kubernetes Secrets integration.
5. Kubernetes cluster with a NetworkPolicy-capable CNI, ingress TLS, Prometheus Operator, storage and capacity.
6. Approved model-provider accounts/endpoints, data-retention policy and spend limits.
7. A hardened remote sandbox platform and its credentials/service identity.
8. Domain/DNS, external access policy, SLOs, on-call ownership and rollback authority.

## Release gates

No customer traffic should be routed until all P0 acceptance criteria pass, the tag-based signed container/Helm release is verified, the external dependencies pass restore/failover tests, the sandbox control-plane boundary is approved, and a canary deployment demonstrates health under representative load.

No repository-only workflow can prove the availability or security of an external production environment.
