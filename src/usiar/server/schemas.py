"""Strict public API schemas."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class ResearchSubmission(StrictModel):
    case: dict[str, Any]
    project_id: UUID | None = None
    include_source_context: bool = False
    verification_image: str | None = None
    verification_command: list[str] | None = None
    verification_timeout: int = Field(default=300, ge=1, le=1800)

    @field_validator("verification_command")
    @classmethod
    def validate_command(cls, value):
        if value is not None and (
            not value or len(value) > 64 or any(not isinstance(part, str) or not part or "\x00" in part or len(part) > 500 for part in value)
        ):
            raise ValueError("verification_command must be a bounded non-empty argv list")
        return value


class JobResponse(StrictModel):
    id: UUID
    project_id: UUID | None
    status: str
    result: dict[str, Any] | None = None
    error_code: str | None = None
    attempts: int
    checkpoint: dict[str, Any] | None = None
    heartbeat_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ProjectResponse(StrictModel):
    id: UUID
    name: str
    artifact_sha256: str
    artifact_size: int
    status: str
    created_at: datetime


class KnowledgeResponse(StrictModel):
    results: list[dict[str, Any]]


class KnowledgeReview(StrictModel):
    decision: Literal["verified", "rejected"]
    reviewer_note: str = Field(min_length=3, max_length=2000)
    evidence: list[dict[str, Any]] = Field(default_factory=list, max_length=50)
    verification: list[dict[str, Any]] = Field(default_factory=list, max_length=50)

    @field_validator("verification")
    @classmethod
    def require_positive_verification_for_verified(cls, value, info):
        if info.data.get("decision") == "verified":
            if not value or not any(item.get("result") in {"passed", "verified", "confirmed"} for item in value):
                raise ValueError("verified decisions require at least one passing verification record")
        return value


class TelemetryEventInput(StrictModel):
    event_id: str | None = Field(default=None, max_length=128)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    service_name: str = Field(min_length=1, max_length=200)
    event_type: str = Field(min_length=1, max_length=100)
    severity: Literal["debug", "info", "warning", "error", "fatal"] = "info"
    message: str = Field(min_length=1, max_length=8000)
    trace_id: str | None = Field(default=None, max_length=64)
    span_id: str | None = Field(default=None, max_length=32)
    attributes: dict[str, Any] = Field(default_factory=dict, max_length=50)

    @field_validator("occurred_at")
    @classmethod
    def require_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("occurred_at must include a timezone")
        return value


class TelemetryBatch(StrictModel):
    project_id: UUID | None = None
    events: list[TelemetryEventInput] = Field(min_length=1, max_length=250)


class TelemetryIngestResponse(StrictModel):
    accepted: int
    duplicates: int
