# USIAR — Universal Software Intelligence & Autonomous Repair

An extensible research-and-repair engine for arbitrary software behavior, not a catalogue of popular bug classes.

**Status: research preview / executable foundation, not production-ready.** The implementation models behavioral deviations, profiles projects, stores provenance-aware repair patterns, orchestrates configurable research roles, supports trusted detector plugins, offers a loopback-first local API, and provides an opt-in Docker test runner. It does not claim universal bug detection, complete automatic repair, formal correctness, or safe autonomous deployment.

## Install and run

Requires Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate  # Windows PowerShell: .venv\\Scripts\\Activate.ps1
pip install -e .
usiar profile .
usiar research examples/unknown-problem.json --db .usiar/knowledge.sqlite3
```

Without a configured model, research returns `needs_model_or_more_evidence` rather than inventing a diagnosis. Configure a single OpenAI-compatible endpoint with `USIAR_BASE_URL`, `USIAR_MODEL`, and optional `USIAR_API_KEY`; or configure role-specific `USIAR_EXPLORER_*`, `USIAR_THEORIST_*`, `USIAR_SKEPTIC_*`, and `USIAR_SYNTHESIZER_*` variables. Keep credentials out of source control.

## Capabilities in this preview

- Open-ended behavioral-deviation case model (expected vs observed behavior, evidence, constraints, acceptance criteria).
- Conservative project profiler; it records file/manifest/language metadata, not semantic understanding of every source file.
- SQLite FTS5/lexical repair-pattern store with `proposed`, `verified`, and `rejected` trust states.
- Staged multi-role research: explorer and theorist; skeptic reviews their findings; synthesizer receives both the findings and critique.
- Trusted Python entry-point extension groups for detectors, indexers, retrievers, experiment runners, and verifiers. Only detector plugins are invoked by this preview.
- Loopback-first HTTP API.
- Opt-in Docker command runner using a digest-pinned image, a disposable copy, no network, unprivileged UID, dropped capabilities, and resource limits.

## Commands

```bash
usiar profile PATH
usiar research CASE.json [--project PATH]
usiar knowledge add PATTERN.json
usiar knowledge search TEXT [--verified-only]
usiar serve --host 127.0.0.1 --port 8765
```

API endpoints: `GET /health`, `GET /v1/plugins`, `POST /v1/research`, `POST /v1/knowledge/search`, `POST /v1/knowledge/propose`. Non-loopback binding requires `USIAR_API_TOKEN`, but the built-in server is not an internet-ready production API.

## Verification

```bash
python -m unittest discover -s tests -v
python -m compileall -q src tests
```

See `docs/ARCHITECTURE.md`, `docs/OPEN_SOURCE_STACK.md`, `docs/SECURITY.md`, and `docs/ROADMAP.md`. The open-source stack document distinguishes integrations actually present from planned adapters.
