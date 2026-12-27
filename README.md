# USIAR — Universal Software Intelligence & Autonomous Repair

USIAR investigates **arbitrary software-behavior deviations** rather than relying on a closed list of common bug classes. A case can describe expected behaviour, observed behaviour, evidence, environment, hypotheses, experiments, candidate solutions and verification criteria.

**Status: production-oriented service foundation; live production qualification is not complete.** The repository now includes a tenant-scoped FastAPI service, PostgreSQL row-level security, scoped API keys, audit events, a transactional outbox, Redis/RQ workers, object storage, telemetry ingestion, OpenTelemetry/Prometheus instrumentation, Docker Compose, and a hardened-by-default Kubernetes Helm chart. CI tests the PostgreSQL integration and deployment templates; the release workflow builds, scans and signs container images. A real deployment still requires customer infrastructure, secret provisioning, backup/restore drills, a hardened remote sandbox, load/failover validation and operational approval.

## What is implemented

- Open-ended behavioural-deviation case model and staged multi-role research: explorer, theorist, skeptic and synthesizer.
- Project profiling, bounded source excerpt retrieval with best-effort secret redaction, SARIF 2.1.0 ingestion, and trusted Python detector entry points.
- SQLite local knowledge store plus tenant-scoped PostgreSQL knowledge persistence for the service API. Candidate knowledge is proposed until reviewed; model output is not trusted as executable code.
- Multi-tenant API with short-lived/scoped API keys, per-tenant PostgreSQL RLS, audit trail, idempotent job submission, rate limits and bounded uploads.
- Project archive validation, SHA-256 artifact checks, S3-compatible storage, telemetry redaction/ingestion, readiness checks and metrics.
- PostgreSQL transactional outbox and separate Redis/RQ dispatcher/worker roles for durable job submission and retry processing, with tenant-scoped stage checkpoints, heartbeat, progress reporting and cooperative cancellation.
- Disposable Docker test runner with digest-pinned images, no network, non-root UID, dropped capabilities, resource limits and timeout cleanup. This is defense-in-depth, not a hostile-code VM boundary.
- Docker Compose local stack and a Kubernetes Helm deployment template with non-root/read-only pods, security context, NetworkPolicies, HPA/PDB, migration hooks and external secret references.
- CI across Python 3.11–3.13 with PostgreSQL integration, Compose validation and Helm lint/render; container build, image scan, SBOM/provenance and Cosign signing on the release path.

## Run the local stack

Requires Docker Compose v2. Copy the example file and replace **every** placeholder with a unique secret before starting:

```bash
cp .env.example .env
docker compose config --quiet
docker compose up --build -d
docker compose ps
curl --fail http://127.0.0.1:8080/health/ready
```

The Compose topology includes PostgreSQL, Redis, Adobe S3Mock as an S3 API emulator, API, worker, dispatcher and the local observability stack. The API binds to loopback at `127.0.0.1:8080`; Grafana is loopback-bound at `127.0.0.1:3000`. S3Mock is only for local development and integration tests; it is not durable production storage. Production must use an external HTTPS S3-compatible service with versioning and server-side encryption. The example Compose configuration is not a public production installation.

Provision a tenant and issue a scoped key from the operator profile:

```bash
docker compose --profile ops run --rm db-admin create-tenant --name Example --slug example
docker compose --profile ops run --rm db-admin issue-key --tenant example --name local-client --scopes projects:read,projects:write,research:read,research:write,knowledge:read,telemetry:write --ttl-days 90
```

The plaintext API key is printed once. Store it in a secret manager and do not paste it into logs, source control, or issue comments. See [API and deployment operations](deploy/helm/usiar/README.md) for the external-service Kubernetes deployment.

## Service API

The service API uses `Authorization: Bearer <api-key>` and enforces the scopes assigned to that key.

| Endpoint | Purpose |
|---|---|
| `GET /health/live` | Liveness |
| `GET /health/ready` | PostgreSQL, Redis and object-store readiness |
| `GET /metrics` | Prometheus metrics; requires the configured metrics token |
| `POST /v1/projects` / `GET /v1/projects/{id}` | Upload and inspect a validated project artifact |
| `POST /v1/research-jobs` / `GET /v1/research-jobs/{id}` | Submit and inspect research jobs |
| `POST /v1/research-jobs/{id}/cancel` | Request job cancellation |
| `POST /v1/telemetry/events` | Ingest redacted runtime events |
| `GET /v1/knowledge?q=...` | Search tenant knowledge |
| `POST /v1/knowledge/{pattern_id}/review` | Review a proposed knowledge record |
| `POST /v1/api-keys/{key_id}/revoke` | Revoke another key in the same tenant |

The OpenAPI UI is available only outside `production`. Key and tenant provisioning is an offline operator task (`python -m usiar.server.admin --help`), not a public self-service endpoint.

## Local research engine

For CLI-only experiments, install the Python package:

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[dev]"
usiar profile .
usiar research examples/unknown-problem.json --db .usiar/knowledge.sqlite3
```

Without a configured model, research returns `needs_model_or_more_evidence` rather than fabricating a diagnosis. A single OpenAI-compatible endpoint can be configured with `USIAR_BASE_URL`, `USIAR_MODEL` and `USIAR_API_KEY`, or use separate role-specific `USIAR_EXPLORER_*`, `USIAR_THEORIST_*`, `USIAR_SKEPTIC_*` and `USIAR_SYNTHESIZER_*` settings. Source excerpts are opt-in, bounded and best-effort redacted. Do not treat redaction as a complete secret scanner.

## Production Kubernetes deployment

The Helm chart expects external PostgreSQL, Redis and S3-compatible object storage. It does not install or make those dependencies highly available. Configure TLS/CA verification, encryption, secret-manager-backed Kubernetes Secrets, exact egress CIDRs, ingress TLS, monitoring and immutable image digests before enabling live traffic.

Start with [the Helm deployment runbook](deploy/helm/usiar/README.md) and [the production readiness notes](docs/PRODUCTION_DEPLOYMENT.md). Do not use the local Compose example as an internet-facing production deployment. The step-by-step [production execution plan](docs/PRODUCTION_PLAN.md) and [operations incident runbook](docs/OPERATIONS.md) show what is implemented and which external gates remain.

## Research limits and trust boundaries

USIAR does not claim universal bug detection, formal correctness, or autonomous production repair. Structural/call graphs, cross-language semantic retrieval, generated patches, fuzzing/solver-backed loops, checkpointable cancellation, per-tenant model budgets, hardened remote execution, signed research evidence bundles, automatic canaries/rollback and a public benchmark suite remain future work.

Repository content, telemetry, retrieved documents and model output are untrusted. Plugins execute in-process and must be trusted. Docker sandboxing is not equivalent to a dedicated remote VM. Passing a test suite is evidence, not proof. No candidate repair is silently merged or deployed.

The hosted API currently returns HTTP 501 if patch verification is requested because a remote VM/microVM sandbox is not implemented; it never pretends the Kubernetes worker ran a Docker sandbox. Local CLI sandbox testing remains available. Do not enable hostile-source execution in production until the remote runner is independently hardened and tested.

## Verification

```bash
python -m compileall -q src tests
python -m unittest discover -s tests -v
helm lint deploy/helm/usiar
```

See [Architecture](docs/ARCHITECTURE.md), [Security model](docs/SECURITY.md), [Roadmap](docs/ROADMAP.md), [Open-source integration map](docs/OPEN_SOURCE_STACK.md), and [optional Codex PR review](docs/CODEX_REVIEW.md).

## License

MIT. See [LICENSE](LICENSE).
