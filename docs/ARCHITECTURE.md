# Architecture

USIAR has two related execution surfaces: a local research engine and a tenant-scoped asynchronous service. The service adds durable job handling and artifact storage around the research engine; it does not turn model output into trusted code.

## 1. Open-ended problem representation

A case describes expected behavior (when known), observed behavior, evidence, environment, hypotheses, experiments, and acceptance criteria. No predefined bug taxonomy is required. Unknowns and competing explanations remain explicit.

## 2. Research pipeline

`case → project profile → knowledge retrieval → explorer/theorist hypotheses → skeptical critique → synthesis → experiment/verification plan → reviewed learning`

Explorer searches for related mechanisms and prior art. Theorist proposes explanations beyond familiar taxonomies. Skeptic tries to falsify candidate explanations and identify missing evidence. Synthesizer consolidates the evidence and proposes next steps. These are workflow roles, not proof of independent reasoning; genuine independence requires separate model/provider configurations or deterministic non-LLM validators.

The model gateway accepts OpenAI-compatible endpoints, has bounded responses, expects structured output and treats model responses as untrusted data. Prompts omit source text by default. Source excerpts require explicit opt-in and are bounded and best-effort redacted.

## 3. Persistence and knowledge

The CLI supports a local SQLite FTS5/lexical knowledge store. The service uses PostgreSQL as its source of truth, including tenant-scoped knowledge patterns, research jobs, project metadata, audit events, runtime telemetry and a transactional outbox. Knowledge records have `proposed`, `verified` and `rejected` states; a review transition records evidence and reviewer provenance. The state label does not independently prove that evidence is correct.

PostgreSQL row-level security is forced for tenant-owned tables. The API runtime role, dispatcher role and offline operator role are distinct, non-superuser roles without `BYPASSRLS`. The application sets a transaction-local tenant identity and reasserts it immediately before tenant-scoped writes. The dispatcher has a separate table policy for outbox delivery. The API role can read only its own outbox metadata columns needed by SQLAlchemy `INSERT ... RETURNING`; it cannot read event payloads.

## 4. Asynchronous service topology

`client → FastAPI/auth/rate-limit → PostgreSQL transaction(job + audit + outbox) → outbox dispatcher → Redis/RQ → worker → research engine → PostgreSQL result`

- **API:** API-key authentication, explicit scopes, tenant context, bounded request/upload sizes, archive checks, idempotency keys, request IDs, security headers, CORS allowlist, readiness/liveness endpoints and authenticated metrics.
- **PostgreSQL:** canonical tenant/job/knowledge/audit state, transactional outbox and RLS.
- **Object store:** S3-compatible project artifact storage, SHA-256 digest recorded in PostgreSQL and verified again before worker extraction.
- **Dispatcher:** uses a narrowly scoped database role, row locks with `SKIP LOCKED`, deterministic RQ job identifiers and retry configuration.
- **Worker:** fetches and verifies the project artifact, builds a disposable workspace, loads bounded telemetry and invokes the research engine. Jobs are retried and state changes are audited.
- **Redis/RQ:** asynchronous work queue. PostgreSQL remains the source of truth for submitted work.
- **Observability:** OpenTelemetry traces/logs and Prometheus metrics; local Compose includes Collector, Tempo, Loki, Prometheus and Grafana.

Running jobs now persist tenant-scoped stage checkpoints and heartbeat timestamps. Cancellation is cooperative between profiling, detector, retrieval, model-role and knowledge-persistence stages. Active local Docker verification polls the tenant cancellation flag and force-removes its named container, including a second daemon cleanup after the Docker CLI exits. An in-flight provider HTTP request is not forcibly interrupted and may finish within its configured provider timeout. Stale-worker lease recovery and queue-depth autoscaling remain future work.

## 5. Artifact and execution boundaries

Project uploads are gzip-tar archives. Extraction rejects absolute/traversal paths, symlinks, hardlinks, special files, duplicate entries and common credential paths, and enforces file-count and unpacked-size limits. Artifact digests are checked again before a worker uses the project.

Patch and test verification operates on a disposable copy. The local Docker runner requires a digest-pinned image, disables network access, uses a non-root UID, drops capabilities, limits memory/CPU/PIDs, mounts a temporary writable workspace and attempts daemon-side cleanup on timeout. Docker daemon access remains privileged and container escapes are possible. This is not a hardened hostile-code boundary.

The Helm application chart does not mount the Docker socket or grant privileged host access. A production installation that runs untrusted tests must integrate a separately operated remote VM/microVM sandbox and explicitly allow only its control-plane egress.

## 6. Deployment topology

- **Docker Compose:** local integrated stack for PostgreSQL, Redis, MinIO, API, worker, dispatcher and observability. It binds user interfaces to loopback and uses development-mode local dependencies; it is not an internet-facing production deployment.
- **Kubernetes Helm:** application tier only. It expects external PostgreSQL, Redis and S3-compatible object storage, TLS and certificate verification, secret-manager-backed Kubernetes Secrets, explicit NetworkPolicy egress, ingress/TLS, and a monitoring stack. It includes non-root/read-only pod settings, dropped capabilities, seccomp, probes, HPA/PDB and ordered role/migration hooks.

Container CI builds multi-platform images, scans sources/images and attaches SBOM/provenance; the release path signs the immutable image digest with GitHub OIDC/Cosign. Deployments should pin the published digest, not a mutable tag.

## 7. Remaining production work

The repository contains a production-oriented application tier and release/deployment templates, not a verified hosted service. A production owner must still qualify the external data services, backups/PITR, Redis failover, object-store recovery, secret rotation, ingress/network policy, cost controls, hardened remote sandboxing, load/chaos/security testing, SLOs/alerts and rollback. The research engine also still lacks complete structural/causal graphs, hybrid retrieval, autonomous patch generation and independent benchmark evidence.
