"""Shared domain contracts. Identifiers exclude names and direct patient identifiers."""

from __future__ import annotations
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class CDGrade(StrEnum):
    NONE = "0"
    I = "I"
    II = "II"
    IIIA = "IIIa"
    IIIB = "IIIb"
    IVA = "IVa"
    IVB = "IVb"
    V = "V"


GRADE_RANK = {grade: rank for rank, grade in enumerate(CDGrade)}
TrafficLight = Literal["Green", "Yellow", "Red"]


class EvidenceSpan(BaseModel):
    doc_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=4000)
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)

    @property
    def grounded(self) -> bool:
        return self.char_start is not None and self.char_end is not None and self.char_end > self.char_start


class Deviation(BaseModel):
    description: str = Field(min_length=1, max_length=4000)


class Intervention(BaseModel):
    description: str = Field(min_length=1, max_length=4000)
    category: Literal["none", "medication", "procedure", "organ_support", "death"]
    anesthesia: Literal["NONE", "UNKNOWN", "LA", "CA", "INTRINSIC"] = "NONE"
    organ_systems: int = Field(default=0, ge=0)


class CandidateEvent(BaseModel):
    event_id: str = Field(min_length=1, max_length=64)
    day_offset: int
    deviation: Deviation
    interventions: list[Intervention] = Field(default_factory=list)
    evidence: list[EvidenceSpan] = Field(min_length=1)
    perspective: Literal["full", "masked", "both"] = "both"
    causal_group: str | None = None


class ComplicationEvent(CandidateEvent):
    grade: CDGrade | None = None
    candidate_set: tuple[CDGrade, ...] = ()
    rule_reason: str = ""


class QualityAssessment(BaseModel):
    assessment_id: str = Field(min_length=1, max_length=64)
    case_id: str = Field(min_length=1, max_length=64)
    version: int = Field(default=1, ge=1)
    status: Literal["preliminary", "final", "amended"]
    traffic_light: TrafficLight
    explanation_cs: str = Field(min_length=1, max_length=8000)
    grade: CDGrade
    candidate_set: tuple[CDGrade, ...] = ()
    cci: float = Field(default=0, ge=0, le=100)
    events: list[ComplicationEvent] = Field(default_factory=list)
    correctness_probability: float | None = Field(default=None, ge=0, le=1)
    conformal_cluster: str | None = None
    signed_by: str | None = None
    original_ai_draft_id: str | None = None
    replaces_assessment_id: str | None = None


__all__ = [
    "CDGrade", "GRADE_RANK", "TrafficLight", "EvidenceSpan", "Deviation", "Intervention",
    "CandidateEvent", "ComplicationEvent", "QualityAssessment",
]
