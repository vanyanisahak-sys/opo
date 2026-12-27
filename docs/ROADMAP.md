# Roadmap — measured capability expansion

## Foundation (this release)
- [x] Open-ended behavioral-deviation case model.
- [x] Conservative project profiler.
- [x] SQLite repair-pattern store with trust states and provenance fields.
- [x] Configurable multi-role OpenAI-compatible model gateway.
- [x] Research orchestration with explicit unknowns and no-provider fallback.
- [x] Opt-in disposable Docker command runner.
- [x] Preflight-validated unified patch application to a disposable copy before explicit test execution.
- [x] Optional research-to-patch verification when the user supplies a digest-pinned image and explicit test argv.
- [x] Automatically persist generated repair patterns as proposed knowledge with case and patch provenance.
- [x] Import SARIF 2.1.0 findings from existing analysis tools within a selected project.
- [x] Local loopback-first HTTP API and trusted Python entry-point extension groups.
- [x] Unit tests and CI workflow.

## Evidence and project understanding
- [ ] Adapter SDK and plugin discovery for indexers, retrievers, experiment runners and verifiers.
- [ ] Structural graph via Tree-sitter + SCIP/LSIF and language-specific AST adapters.
- [ ] Call/dataflow graph via Joern/CodeQL where license and runtime allow.
- [ ] Runtime event/trace ingestion via OpenTelemetry and error-monitoring adapters.
- [ ] Contracts and invariants extracted from tests, schemas, API specs, migrations and user requirements.
- [ ] Secret-safe repository chunking with provenance and access controls.

## Retrieval and generalization
- [ ] Hybrid BM25 + dense + structural + graph retrieval.
- [ ] Cross-language mechanism normalization and analogy scoring.
- [ ] Source commit/PR/test provenance and license compatibility checks.
- [ ] Verified outcome feedback, counterexample index and negative-example retrieval.
- [ ] Knowledge de-duplication, temporal validity and dependency-version awareness.

## Autonomous research and synthesis
- [ ] Experiment design with information-gain scoring and explicit cost/risk budgets.
- [ ] Reproducible test minimization, delta debugging, fuzzing and metamorphic testing.
- [ ] CEGIS loop using solver-backed invariants where possible.
- [ ] Candidate patch generation from agent proposals against disposable worktrees (current version accepts a user-supplied diff for verification).
- [ ] Patch AST/path validation, no arbitrary script execution, static policy gate.
- [ ] Independent verification and mutation testing.

## Production
- [ ] Authenticated API, roles/permissions, multi-tenant isolation and audit.
- [ ] Durable queue, worker orchestration, cancellation and checkpointing.
- [ ] Provider routing, model evaluation, budget controls and failure recovery.
- [ ] Reproducible sandbox images and remote isolated execution.
- [ ] Signed evidence bundles, release gates, canary and automatic rollback.
- [ ] External benchmark suite across languages, platforms and non-bug behavior deviations.

A milestone is complete only when tests and evidence are checked in. A checkbox is not a deployment claim.
