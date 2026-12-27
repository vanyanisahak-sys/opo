# USIAR — Universal Software Intelligence & Autonomous Repair

An extensible research-and-repair engine for **arbitrary software behavior**, not a catalogue of popular bug classes. The primary unit is a behavioral deviation: expected behavior, observed behavior, evidence, context, hypotheses, experiments, candidate solutions, and verification.

**Status: research preview / executable foundation, not production-ready.** This repository provides a working local core, SQLite knowledge store, project profiler, staged multi-role research, bounded source-context retrieval, SARIF 2.1.0 ingestion, trusted detector extension points, local HTTP API, disposable patch verification, and an opt-in Docker test runner. It does not claim complete automatic repair, universal bug detection, formal correctness, or safe autonomous deployment.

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
- Loopback-first local HTTP API.
- Unified-diff preflight and disposable patch testing. Generated patches can be tested only when the caller supplies a digest-pinned image and explicit test argv.
- Opt-in Docker command runner with no network, an unprivileged UID, dropped Linux capabilities, output bounds, and basic resource limits.
- GitHub Actions CI matrix for Python 3.11–3.13.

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

See `docs/ARCHITECTURE.md`, `docs/OPEN_SOURCE_STACK.md`, `docs/SECURITY.md`, `docs/ROADMAP.md`, and the [optional Codex pull-request review](docs/CODEX_REVIEW.md). The open-source stack document distinguishes implemented integration points from planned upstream adapters.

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
