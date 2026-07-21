"""Stable structured models shared by verification and MCP tools."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class VerificationStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"
    ERROR = "ERROR"


class CriterionStatus(StrEnum):
    PASS = "PASS"
    FAIL = "FAIL"
    INCONCLUSIVE = "INCONCLUSIVE"
    ERROR = "ERROR"


class CriterionSpec(BaseModel):
    id: str
    description: str
    kind: str
    hard: bool = True
    expected: Any = None
    tolerance_mm: float | None = None
    orientation_sensitive: bool = False
    automatically_verifiable: bool = True


class NormalizedPrompt(BaseModel):
    original: str
    units: str = "mm"
    criteria: list[CriterionSpec] = Field(default_factory=list)
    ambiguities: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    non_verifiable: list[str] = Field(default_factory=list)


class CriterionResult(BaseModel):
    id: str
    description: str
    kind: str
    hard: bool
    status: CriterionStatus
    expected: Any = None
    detected: Any = None
    tolerance_mm: float | None = None
    orientation_sensitive: bool = False
    method: str
    evidence: str
    confidence: float = Field(ge=0.0, le=1.0)


class GeometryProperties(BaseModel):
    bounding_box_mm: tuple[float, float, float]
    volume_mm3: float
    area_mm2: float
    center_of_mass_mm: tuple[float, float, float]
    solids: int
    shells: int
    faces: int
    edges: int
    vertices: int
    valid: bool
    disconnected_bodies: bool
    cadquery_version: str | None = None


class PhaseTimings(BaseModel):
    total_ms: float = 0.0
    static_validation_ms: float = 0.0
    prompt_normalization_ms: float = 0.0
    compilation_ms: float = 0.0
    export_ms: float = 0.0
    geometry_analysis_ms: float = 0.0
    rendering_ms: float = 0.0
    api_ms: float = 0.0


class GeometryExecution(BaseModel):
    success: bool
    error: str | None = None
    geometry: GeometryProperties | None = None
    artifacts: dict[str, str] = Field(default_factory=dict)
    timings: PhaseTimings = Field(default_factory=PhaseTimings)
    stdout: str = ""
    stderr: str = ""
    exit_code: int | None = None
    cache_used: bool = False


class VerificationResult(BaseModel):
    """Versioned verification response; legacy keys stay at the top level."""

    schema_version: str = "1.0"
    status: VerificationStatus
    reasoning: str
    criteria: str
    adherence_score: float = Field(default=0.0, ge=0.0, le=1.0)
    criterion_results: list[CriterionResult] = Field(default_factory=list)
    verified_criteria: list[str] = Field(default_factory=list)
    failed_criteria: list[str] = Field(default_factory=list)
    inconclusive_criteria: list[str] = Field(default_factory=list)
    normalized_prompt: NormalizedPrompt | None = None
    geometry: GeometryProperties | None = None
    compilation_errors: list[str] = Field(default_factory=list)
    artifacts: dict[str, str] = Field(default_factory=dict)
    timings: PhaseTimings = Field(default_factory=PhaseTimings)
    cache_used: bool = False
    correction_suggestions: list[str] = Field(default_factory=list)
    diagnostics: dict[str, Any] = Field(default_factory=dict)


class GenerationResult(BaseModel):
    status: str
    message: str
    description: str
    parameters: str = ""
    generated_code: str | None = None
