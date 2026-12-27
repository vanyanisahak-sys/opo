# USIAR — Universal Software Intelligence & Autonomous Repair

An extensible research-and-repair engine for **arbitrary software behavior**, not a catalogue of popular bug classes. The primary unit is a behavioral deviation: expected behavior, observed behavior, evidence, context, hypotheses, experiments, candidate solutions, and verification.

**Status: production-service architecture and deployment candidate; not yet production-validated in a live customer environment.** The repository contains the local research core plus a tenant-scoped FastAPI service, PostgreSQL/RLS data layer, API-key authentication, durable outbox and Redis/RQ workers, project artifact storage, runtime telemetry ingestion, observability stack, Docker Compose, Kubernetes Helm deployment, and a signed-container release workflow. It does not claim complete automatic repair, universal bug detection, formal correctness, or safe autonomous deployment.

## Install and run

Requires Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate  # Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -e .
usiar profile .
usiar research examples/unknown-problem.json --db .usiar/knowledge.sqlite3
```

Without a configured model, research returns `needs_model_or_more_evidence` rather than inventing a diagnosis. Configure one OpenAI-compatible endpoint with `USIAR_BASE_URL`, `USIAR_MODEL`, and optional `USIAR_API_KEY`, or configure role-specific `USIAR_EXPLORER_*`, `USIAR_THEORIST_*`, `USIAR_SKEPTIC_*`, and `USIAR_SYNTHESIZER_*` variables. Role-specific settings override generic settings. Keep credentials out of source control.

Source text is never sent to models unless `--include-source-context` is explicitly passed (or `include_source_context: true` is supplied to the local API). Selected excerpts are size-bounded, relevance-ranked, and passed through best-effort secret redaction. This is not a complete secret scanner; treat repository content as confidential and review provider data policies before enabling it.

## Implemented in this preview

- Open-ended behavioral-deviation case model; no fixed bug taxonomy is required.
- Conservative project profiler and optional source excerpt retrieval.
- SQLite FTS5/lexical repair-pattern store with `proposed`, `verified`, and `rejected` trust states. AI candidates are automatically learned as `proposed`, never silently promoted.
- Staged model workflow: explorer and theorist produce findings; skeptic challenges them; synthesizer receives discovery results and critique.
- Built-in SARIF 2.1.0 detector for importing results from external analyzers.
- Trusted Python entry-point extension groups for detectors, indexers, retrievers, experiment runners, and verifiers.
- Tenant-scoped FastAPI service with hashed API keys, scope checks, rate limiting, audit records, and PostgreSQL row-level security (RLS).
- Bounded project archive uploads with SHA-256 integrity verification and S3-compatible artifact storage.
- Durable research-job submission through a transactional PostgreSQL outbox; Redis/RQ dispatcher and workers support retries, cancellation, idempotency, and runtime-event ingestion.
- Runtime telemetry API with event de-duplication, secret redaction, and trace/span correlation.
- OpenTelemetry traces, metrics, and structured logs; Docker Compose provisions Prometheus, Grafana, Loki, and Tempo for local operations.
- Kubernetes Helm chart with separated API/worker/dispatcher Deployments, migration/bootstrap Jobs, NetworkPolicies, probes, HPA, PDB, ServiceMonitor, and externally managed PostgreSQL/Redis/S3.
- GitHub Actions CI for Python 3.11–3.13, PostgreSQL integration, Helm lint/render, and digest-pinning tests.
- Container release workflow builds multi-architecture images, scans source and image with Trivy, emits SBOM/provenance, signs OCI digests with Cosign, and packages a Helm chart on version tags. The tag-release publication path must still be exercised before claiming a public release.

## Commands

```bash
usiar profile PATH
usiar research CASE.json [--project PATH] [--include-source-context]
usiar research CASE.json --verify-image IMAGE --test-argv-json '["pytest","-q"]'
usiar knowledge add PATTERN.json
usiar knowledge search TEXT [--verified-only]
usiar serve --host 127.0.0.1 --port 8765
usiar verify-patch PATH --patch-file candidate.diff --image "python:3.13-slim@sha256:<64-hex-digest>" -- python -m unittest
usiar sandbox-run PATH --image "python:3.13-slim@sha256:<64-hex-digest>" -- python -m unittest
```

The Docker runner uses `--pull=never`: obtain and verify the image separately. Docker is defense-in-depth, not a hardened VM boundary; do not run hostile code on a valuable host.

## Production service

The local CLI is useful for standalone research. For multi-user operation, run the service components separately:

- **API** authenticates scoped API keys and accepts bounded project uploads and research requests.
- **PostgreSQL** stores tenants, projects, jobs, knowledge, telemetry, audit events and an outbox. Tenant isolation is enforced by row-level security; migration-owner, runtime, dispatcher and operator roles are separate.
- **Dispatcher + Redis/RQ workers** turn committed outbox rows into repeatable jobs. Worker execution records runtime evidence and proposes repair candidates without modifying the uploaded source artifact.
- **S3-compatible object storage** stores project artifacts using checksum verification and server-side encryption.
- **Observability** uses OpenTelemetry Collector with Prometheus, Grafana, Loki and Tempo.

For a single-host engineering environment:

```bash
cp .env.example .env
# Replace every placeholder with unique random secrets.
docker compose config --quiet
docker compose up -d --build
```

For a Kubernetes cluster, see [Helm deployment instructions](deploy/helm/usiar/README.md). Use external, backed-up PostgreSQL, Redis and S3-compatible storage; install secrets through a secret manager; configure actual egress CIDRs; and deploy the Helm chart by the verified image digest rather than a mutable tag.

The included Helm chart and Compose stack are reference deployment artifacts. A live production rollout still requires environment-specific TLS/CA verification, secret-manager integration, backup/restore drills, load and failure testing, policy review, and a hardened remote sandbox for hostile repository execution. No production customer environment has been deployed from this repository by this workflow.

## Import existing analyzer results

USIAR does not try to reimplement every scanner. Run trusted tools such as Semgrep or CodeQL using your own policy/configuration, export a SARIF 2.1.0 report into the project tree, then set `USIAR_SARIF_FILES=reports/security.sarif` (multiple paths may be separated by the platform path separator). USIAR imports bounded findings as untrusted evidence, preserving tool name, rule ID, level, file, line, and fingerprint metadata. It does not execute the scanner or treat a finding as a confirmed root cause.

## Model roles

Each role can use a separate model and endpoint. A single configured endpoint may serve all roles. Role prompts are workflow stages, not proof of independent reasoning. Meaningful independent verification should use different model implementations/configurations and deterministic analysis tools.

## Local HTTP API

Endpoints: `GET /health`, `GET /v1/plugins`, `POST /v1/research`, `POST /v1/knowledge/search`, and `POST /v1/knowledge/propose`. A non-loopback bind is refused unless `USIAR_API_TOKEN` is set; with a token configured, requests must use `Authorization: Bearer ...`. The built-in server is not an internet-ready production API.

## Extension points

Trusted packages can publish entry points under `usiar.detectors`, `usiar.project_indexers`, `usiar.knowledge_retrievers`, `usiar.experiment_runners`, or `usiar.verifiers`. Detector plugins expose `name` and `detect(case_dict, project_profile_dict) -> list[observation_dict]`. Plugins execute in-process and must be trusted. Other adapter groups are reserved for later milestones.

## Verification

```bash
python -m unittest discover -s tests -v
python -m compileall -q src tests
```

See `docs/ARCHITECTURE.md`, `docs/OPEN_SOURCE_STACK.md`, `docs/SECURITY.md`, and `docs/ROADMAP.md`. The open-source stack document distinguishes implemented integration points from planned upstream adapters.

## Security boundaries and non-goals

- The research command never modifies the original project tree.
- LLM-generated shell commands are never executed.
- Repository content, model responses, and retrieved records are untrusted input.
- Source-context redaction is best effort and must not replace a dedicated secret scanner.
- Candidate patches are applied only to disposable copies; passing tests is evidence, not a formal proof of correctness.
- No repair is automatically merged or deployed.
- Production deployment still needs hardened remote sandboxing, authentication/authorization, audit, rate and cost controls, secret management, backup/restore, and operational rollback.

## License

MIT. See `LICENSE`.
