# Open-source integration map

USIAR should reuse mature specialist tools rather than reimplement parsers, analyzers, fuzzers, solvers, or agent runtimes. The core defines adapter boundaries; integrations should be independently installable and version-pinned. This list is an integration plan, not a claim that every tool is already bundled or executed by this preview.

| Capability | Candidate upstream | Planned adapter role | Current state |
|---|---|---|---|
| Multi-language parsing | [Tree-sitter](https://github.com/tree-sitter/tree-sitter) | Project indexer / structural facts | Extension point only |
| Symbol and reference index | [SCIP](https://github.com/sourcegraph/scip) | Project indexer | Extension point only |
| Code property graphs / data flow | [Joern](https://github.com/joernio/joern) | Project indexer / evidence source | Extension point only |
| Static analysis and security rules | [Semgrep](https://github.com/semgrep/semgrep), [CodeQL](https://github.com/github/codeql) | Emit SARIF reports; imported by built-in adapter | SARIF 2.1.0 ingestion implemented; scanner execution remains external |
| Dependency vulnerability intelligence | [OSV-Scanner](https://github.com/google/osv-scanner) | Detector / advisory evidence | Extension point only |
| Static-analysis result interchange | [SARIF 2.1.0](https://sarifweb.azurewebsites.net/) | Built-in SARIF detector | Implemented; report import only |
| Traces, metrics, logs | [OpenTelemetry](https://github.com/open-telemetry) | Runtime evidence ingestion | Domain contract only |
| Property-based testing | [Hypothesis](https://github.com/HypothesisWorks/hypothesis) | Experiment runner / test generator | Planned |
| Coverage-guided fuzzing | [AFL++](https://github.com/AFLplusplus/AFLplusplus) | Experiment runner | Planned |
| Symbolic execution | [KLEE](https://github.com/klee/klee) | Experiment runner / counterexample source | Planned |
| SMT solving | [Z3](https://github.com/Z3Prover/z3) | Invariant checks / synthesis constraints | Planned |
| Coding agent runtime | [OpenHands Software Agent SDK](https://github.com/OpenHands/software-agent-sdk) | Repair executor adapter | Model gateway currently; SDK not wired yet |
| Hybrid/vector retrieval | [Qdrant](https://github.com/qdrant/qdrant) or [pgvector](https://github.com/pgvector/pgvector) | Knowledge retriever | SQLite FTS5 currently |

## Extension contract

Python packages may register entry points in these groups:

- `usiar.detectors`
- `usiar.project_indexers`
- `usiar.knowledge_retrievers`
- `usiar.experiment_runners`
- `usiar.verifiers`

A detector class/factory should provide `name` and `detect(case_dict, project_profile_dict) -> list[observation_dict]`. Other groups are reserved for the adapter SDK milestone and are not called by the current engine. Only install reviewed plugin packages: current extensions execute in the main process.

## Integration rules

1. Pin tool versions and checksum downloaded artifacts.
2. Run tools in disposable sandboxes where they execute third-party repository code or test targets.
3. Preserve source URL, commit, rule ID, tool version, configuration digest, timestamps and output digest for every finding.
4. Normalize findings into evidence without discarding the original artifact reference.
5. Never convert a static-analysis warning into a verified repair pattern until a reproduction and independent regression checks pass.
6. Respect upstream licenses, model/data licenses, source repository licenses and security advisory redistribution terms.
