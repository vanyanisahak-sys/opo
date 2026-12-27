"""Typed domain contracts shared by all USIAR subsystems.

The contracts intentionally model behavior and evidence, not a closed list of
bug categories. Unknown categories are accepted as ordinary descriptive data.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any
import uuid


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


@dataclass(slots=True)
class Evidence:
    kind: str
    description: str
    source: str = "user"
    location: str | None = None
    supports: list[str] = field(default_factory=list)
    contradicts: list[str] = field(default_factory=list)
    observed_at: str = field(default_factory=utc_now)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class Observation:
    description: str
    source: str = "user"
    observed_at: str = field(default_factory=utc_now)
    component: str | None = None
    event_type: str | None = None
    raw_reference: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ProblemCase:
    title: str
    expected_behavior: str | None = None
    observed_behavior: str | None = None
    observations: list[Observation] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    project_root: str | None = None
    constraints: list[str] = field(default_factory=list)
    environment: dict[str, Any] = field(default_factory=dict)
    acceptance_criteria: list[str] = field(default_factory=list)
    case_id: str = field(default_factory=lambda: new_id("case"))
    created_at: str = field(default_factory=utc_now)

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> "ProblemCase":
        if not isinstance(value, dict):
            raise ValueError("case must be an object")
        title = value.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValueError("case.title must be a non-empty string of at most 500 characters")

        def string_list(key: str, maximum: int = 200) -> list[str]:
            raw = value.get(key, [])
            if not isinstance(raw, list) or len(raw) > maximum or any(not isinstance(item, str) for item in raw):
                raise ValueError(f"case.{key} must be a list of at most {maximum} strings")
            return raw

        raw_observations = value.get("observations", [])
        raw_evidence = value.get("evidence", [])
        if not isinstance(raw_observations, list) or len(raw_observations) > 500:
            raise ValueError("case.observations must be a list of at most 500 objects")
        if not isinstance(raw_evidence, list) or len(raw_evidence) > 500:
            raise ValueError("case.evidence must be a list of at most 500 objects")
        observation_fields = {"description", "source", "observed_at", "component", "event_type", "raw_reference", "metadata"}
        evidence_fields = {"kind", "description", "source", "location", "supports", "contradicts", "observed_at", "metadata"}
        observations = []
        for item in raw_observations:
            if not isinstance(item, dict) or not isinstance(item.get("description"), str) or not item["description"].strip():
                raise ValueError("each observation requires a non-empty description")
            observations.append(Observation(**{k: v for k, v in item.items() if k in observation_fields}))
        evidence = []
        for item in raw_evidence:
            if not isinstance(item, dict) or not isinstance(item.get("description"), str) or not isinstance(item.get("kind"), str):
                raise ValueError("each evidence record requires string kind and description fields")
            evidence.append(Evidence(**{k: v for k, v in item.items() if k in evidence_fields}))
        for key in ("expected_behavior", "observed_behavior"):
            if value.get(key) is not None and (not isinstance(value[key], str) or len(value[key]) > 20000):
                raise ValueError(f"case.{key} must be a string of at most 20,000 characters")
        project_root = value.get("project_root")
        if project_root is not None and not isinstance(project_root, str):
            raise ValueError("case.project_root must be a string")
        environment = value.get("environment", {})
        if not isinstance(environment, dict):
            raise ValueError("case.environment must be an object")
        return cls(
            title=title.strip(), expected_behavior=value.get("expected_behavior"),
            observed_behavior=value.get("observed_behavior"), observations=observations,
            evidence=evidence, project_root=project_root,
            constraints=string_list("constraints"), environment=environment,
            acceptance_criteria=string_list("acceptance_criteria"),
            case_id=value.get("case_id", new_id("case")), created_at=value.get("created_at", utc_now()),
        )


@dataclass(slots=True)
class ProjectProfile:
    root: str
    languages: dict[str, int]
    manifests: list[str]
    file_count: int
    total_bytes: int
    entrypoints: list[str] = field(default_factory=list)
    detected_tools: list[str] = field(default_factory=list)
    structural_facts: list[str] = field(default_factory=list)
    fingerprint: str = ""
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Hypothesis:
    hypothesis_id: str
    statement: str
    mechanism: str
    predictions: list[str] = field(default_factory=list)
    evidence_for: list[str] = field(default_factory=list)
    evidence_against: list[str] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    confidence: float | None = None
    origin: str = "model"
    falsification_test: str | None = None


@dataclass(slots=True)
class Experiment:
    experiment_id: str
    question: str
    procedure: str
    distinguishes: list[str] = field(default_factory=list)
    expected_outcomes: dict[str, str] = field(default_factory=dict)
    safety_requirements: list[str] = field(default_factory=list)
    status: str = "proposed"


@dataclass(slots=True)
class SolutionCandidate:
    candidate_id: str
    summary: str
    mechanism: str
    changes: list[str] = field(default_factory=list)
    preconditions: list[str] = field(default_factory=list)
    expected_effects: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    verification_plan: list[str] = field(default_factory=list)
    source_patterns: list[str] = field(default_factory=list)
    patch: str | None = None
    status: str = "proposed"


@dataclass(slots=True)
class ResearchReport:
    case_id: str
    status: str
    project_profile: dict[str, Any]
    retrieved_patterns: list[dict[str, Any]]
    hypotheses: list[dict[str, Any]]
    experiments: list[dict[str, Any]]
    candidates: list[dict[str, Any]]
    uncertainties: list[str]
    next_actions: list[str]
    verification_results: list[dict[str, Any]] = field(default_factory=list)
    learned_patterns: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
