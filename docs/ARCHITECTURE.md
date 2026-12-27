# Architecture

## 1. Problem representation is open-ended

USIAR models a problem as a behavioral deviation with an optional explicit expected contract, observed behavior, observations, evidence, environment, and acceptance criteria. It does not require a pre-existing error taxonomy. The domain accepts novel descriptions and mechanisms.

## 2. Three project graphs (target architecture)

The long-term project model combines:

1. **Structural graph** — files, symbols, modules, calls, data dependencies, build targets, services, APIs, data stores, runtime resources.
2. **Behavioral/causal graph** — events, traces, state transitions, inputs, outputs, temporal relations, observed side effects and candidate causes.
3. **Specification graph** — user-visible contracts, invariants, authorization rules, safety properties, performance objectives, compatibility requirements and operational constraints.

The initial implementation profiles file and manifest structure, offers an explicitly opt-in ranked and redacted source excerpt retriever, imports SARIF 2.1.0 findings through a built-in detector, and exposes trusted entry-point plugin groups for detectors, indexers, retrievers, experiment runners and verifiers. It does not claim to have built semantic or causal graphs yet. Planned adapters include Tree-sitter/SCIP/Joern for structural facts and OpenTelemetry for runtime evidence.

## 3. Research pipeline

`case → project profile → knowledge retrieval → parallel hypotheses → adversarial critique → candidate synthesis → experiment plan → isolated verification → reviewed learning`

Explorer seeks prior art and transfer analogies. Theorist develops mechanisms beyond known taxonomies. Skeptic searches for counter-hypotheses and falsifying experiments. Synthesizer proposes candidate changes. Their output is advisory and untrusted. A role count is not proof of independence; independence requires separately controlled model/provider configurations or non-LLM validators.

## 4. Knowledge model

A repair pattern stores mechanism, violated invariant, problem, solution, preconditions, limitations, affected languages, evidence, verification and provenance. `proposed`, `verified`, and `rejected` are separate trust states. `verified` records require non-empty evidence and verification. This is a minimum gate, not a guarantee that evidence is correct; stronger provenance signatures and reviewer identities are future work.

The initial store uses SQLite FTS5 when present and lexical fallback otherwise. It is not semantic vector retrieval yet. The `KnowledgeStore` is a replaceable adapter boundary; future implementations can combine BM25, embeddings, source-code structural similarity, graph matching, and verified outcome statistics.

## 5. Model integration

Source contents are omitted from prompts by default. The CLI or API caller must explicitly opt in to bounded source excerpts; redaction is best-effort and does not replace a secret scanner.

Each research role can use its own OpenAI-compatible chat-completions endpoint and model. The gateway is disabled by default, has bounded response size/time, treats outputs as JSON-only suggestions and never executes commands. Providers with non-compatible APIs need adapters. API keys are read from environment variables only.

## 6. Execution and repair boundary

The local HTTP API is loopback-first, caps incoming request bodies, avoids logging request content and requires a bearer token for non-loopback binding (and for any request when a token is configured). It is not a hardened public service.

The research engine does not modify project files. The opt-in Docker runner copies the project into a temporary directory and runs a caller-supplied argv in a network-disabled container with reduced capabilities, resource limits and a read-only root filesystem. Candidate patch application, patch path validation, signed provenance, differential/mutation testing, and rollout/rollback orchestration are future milestones. Docker isolation is defense-in-depth, not a formal proof of containment.

## 7. Production target

A production deployment needs authenticated API access, authorization per project, secret management, multi-tenant isolation, audit logs, job queue, durable event ingestion, retention policy, policy engine, reproducible build images, CI integration, rate/cost controls, provider failover, backup/restore, observability, and human approval gates. None is implied by this preview.
