from __future__ import annotations

import math
from typing import Any
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator, model_validator


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StructuralFingerprint(APIModel):
    abstract_archetype: str = Field(min_length=4, max_length=240)
    primary_drivers: list[str] = Field(min_length=1, max_length=12)
    feedback_loops: list[str] = Field(max_length=12)
    bottlenecks: list[str] = Field(max_length=12)
    structural_narrative: str = Field(min_length=20, max_length=2000)


class OutcomeTimeline(APIModel):
    next_30_days: str = Field(min_length=3, max_length=3000)
    next_90_days: str = Field(min_length=3, max_length=3000)
    longer_term: str | None = Field(default=None, max_length=3000)


class HistoricalEventCreate(APIModel):
    title: str = Field(min_length=3, max_length=250)
    region: str = Field(min_length=2, max_length=160)
    year: int = Field(ge=1600, le=2200)
    domain: str = Field(min_length=2, max_length=100)
    description: str = Field(min_length=20, max_length=12000)
    outcome_timeline: OutcomeTimeline
    time_series_values: list[float] | None = Field(default=None, max_length=20000)
    structural_fingerprint: StructuralFingerprint | None = None
    source_url: AnyHttpUrl | None = None

    @field_validator("time_series_values")
    @classmethod
    def validate_series(cls, values: list[float] | None) -> list[float] | None:
        if values is not None:
            if len(values) < 2:
                raise ValueError("time_series_values must contain at least two values")
            if not all(math.isfinite(value) for value in values):
                raise ValueError("time_series_values must contain finite numbers")
        return values


class AnalyzePatternRequest(APIModel):
    context: str = Field(min_length=12, max_length=16000)
    domain: str | None = Field(default=None, min_length=2, max_length=100)
    time_series_values: list[float] | None = Field(default=None, max_length=20000)
    csv_data: str | None = Field(default=None, max_length=2_000_000)
    top_k: int = Field(default=5, ge=1, le=15)

    @field_validator("time_series_values")
    @classmethod
    def validate_series(cls, values: list[float] | None) -> list[float] | None:
        if values is not None:
            if len(values) < 2:
                raise ValueError("time_series_values must contain at least two values")
            if not all(math.isfinite(value) for value in values):
                raise ValueError("time_series_values must contain finite numbers")
        return values

    @model_validator(mode="after")
    def validate_input_series(self) -> "AnalyzePatternRequest":
        if self.time_series_values is not None and self.csv_data is not None:
            raise ValueError("Provide either time_series_values or csv_data, not both")
        return self


class HistoricalEventIngested(APIModel):
    id: UUID
    title: str
    embedding_model: str
    numerical_signature_created: bool


class AnalogEntry(APIModel):
    title: str
    region: str
    year: int
    similarity_score: float = Field(ge=0, le=1)
    why_it_matches: str
    what_happened_next_30_90_days: str
    key_differences_and_risks: list[str]
    source_url: AnyHttpUrl | None = None


class AnalogReport(APIModel):
    input_archetype: str
    structural_fingerprint: StructuralFingerprint
    top_analogs: list[AnalogEntry]
    actionable_watch_signals: list[str]
    scoring_method: str
    numerical_signature: dict[str, Any] | None = None


class SynthesisAnalogDraft(APIModel):
    candidate_id: UUID
    why_it_matches: str
    what_happened_next_30_90_days: str
    key_differences_and_risks: list[str]


class SynthesisDraft(APIModel):
    top_analogs: list[SynthesisAnalogDraft]
    actionable_watch_signals: list[str]
