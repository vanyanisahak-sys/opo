"""Strict public API schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any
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
