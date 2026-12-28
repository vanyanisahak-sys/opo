# Roadmap — measured capability expansion

A checkbox means the implementation and its evidence exist in this repository. It does not claim that a live deployment has passed its operational acceptance tests.

## Core research engine

- [x] Open-ended behavioral-deviation case model without a fixed bug taxonomy.
- [x] Project profiler and opt-in bounded source excerpt retrieval.
- [x] SQLite FTS5/lexical knowledge store with proposed, verified and rejected trust states.
- [x] Multi-role OpenAI-compatible model gateway and staged hypothesis/critique/synthesis workflow.
- [x] SARIF 2.1.0 ingestion through the built-in detector.
- [x] Trusted Python detector entry points.
- [x] Disposable-copy patch validation and opt-in Docker test execution.

## Service foundation

- [x] FastAPI service with scoped API-key authentication and operator-only tenant/key provisioning.
- [x] PostgreSQL tenant isolation with forced RLS, least-privilege runtime/dispatcher/operator roles and integration tests.
- [x] Audit events for security-sensitive tenant actions.
- [x] Project artifact uploads with archive validation, SHA-256 checks and S3-compatible object storage.
- [x] PostgreSQL knowledge persistence and tenant-scoped runtime telemetry ingestion with best-effort redaction.
- [x] Idempotent research-job submissions, PostgreSQL transactional outbox and Redis/RQ dispatcher/worker.
- [x] Retry handling, cancellation requests, readiness/liveness checks, request-size limits and Redis-backed rate limiting.
- [x] Worker rollout drain grace is derived from the RQ job timeout, allowing warm SIGTERM shutdown without a premature Kubernetes SIGKILL.
- [x] OpenTelemetry tracing/log export and Prometheus metrics for the API, dispatcher and worker.
- [x] Docker Compose local service topology and Kubernetes Helm chart with hardened pod defaults, NetworkPolicies, PDB/HPA and migration/role-bootstrap hooks.
- [x] CI across Python 3.11–3.13, PostgreSQL integration tests, Compose config validation and Helm lint/render.
- [x] Multi-platform container release workflow with vulnerability scans, SBOM/provenance and Cosign keyless signing.

## Evidence, repository understanding and retrieval

- [ ] Adapter SDK and out-of-process plugin discovery for indexers, retrievers, experiment runners and verifiers.
- [ ] Structural graph via Tree-sitter, SCIP and language-specific AST adapters.
- [ ] Call/dataflow graph via Joern/CodeQL where license and runtime allow.
- [ ] Runtime trace correlation beyond the current bounded event ingestion model.
- [ ] Contracts and invariants extracted from tests, schemas, API specifications, migrations and user requirements.
- [ ] Secret-safe repository chunking with stronger detection, provenance and access controls.
- [ ] Hybrid BM25 + dense + structural + graph retrieval and cross-language mechanism normalization.
- [ ] Temporal knowledge validity, source commit/PR/test provenance, license compatibility, deduplication and verified-outcome feedback.

## Autonomous research and repair

- [ ] Experiment design with explicit information-gain, time, compute and model-cost budgets.
- [ ] Reproducible test minimization, delta debugging, fuzzing and metamorphic testing.
- [ ] CEGIS loop using solver-backed invariants where practical.
- [ ] Candidate patch generation against disposable worktrees (today the service verifies caller-provided test/patch inputs; it does not auto-repair source trees).
- [ ] AST-aware patch/path validation, deterministic policy gate and mutation testing.
- [ ] Independent verification with genuinely separate model/provider configurations and non-LLM validators.
- [x] Durable stage checkpoints, tenant-scoped progress visibility, cooperative stage cancellation and active Docker sandbox cancellation.
- [x] Cancel in-flight provider HTTP requests when a tenant cancels an active research stage.
- [ ] Add stale-running-job recovery with worker lease fencing and queue-depth autoscaling.

## Production qualification still required

- [ ] Hardened remote VM/microVM sandbox with a separately operated control plane; local Docker isolation is defense-in-depth only.
- [ ] Per-tenant provider allowlists, spend quotas, hard budget enforcement, cost attribution and provider failover.
- [ ] Automated retention/deletion workflows and signed, tamper-evident research evidence bundles.
- [ ] Tested PostgreSQL point-in-time recovery, Redis failover and object-store restore drills with documented RPO/RTO.
- [ ] Load, chaos, penetration and cross-tenant isolation testing against a representative staging deployment.
- [ ] Ingress/DNS/TLS/secret-manager integration, production SLOs/alerts, canary rollout and operator-approved rollback.
- [ ] External benchmark suite across languages, platforms and both bug and non-bug behavior deviations.
- [ ] Formal release acceptance on an actual production-like cluster and service-owner sign-off.

A green unit/integration pipeline is necessary, but it is not a substitute for restore drills, load/failover validation, penetration testing or production SLO evidence.
