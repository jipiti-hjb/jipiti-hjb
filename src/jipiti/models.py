"""Shared domain contracts. Identifiers exclude names and direct patient identifiers."""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator

FHIR_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,63}$")


def validate_fhir_id(value: str, *, field: str = "id") -> str:
    """Reject path-like and other non-FHIR ids instead of writing them into references."""
    if not FHIR_ID_RE.fullmatch(value) or ".." in value:
        raise ValueError(f"{field} must be a FHIR-safe id")
    return value


class CDGrade(StrEnum):
    NONE = "0"
    I = "I"
    II = "II"
    IIIA = "IIIa"
    IIIB = "IIIb"
    IVA = "IVa"
    IVB = "IVb"
    V = "V"


TrafficLight = Literal["Green", "Yellow", "Red"]


class FindingKind(StrEnum):
    """The only clinical type on a finding. Content carries the clinical detail."""

    DEVIATION = "deviation"
    INTERVENTION = "intervention"
    CONTEXT = "context"


class EvidenceSpan(BaseModel):
    """A verbatim quote. Offsets stay unset until the pipeline resolves them."""

    doc_id: str = Field(min_length=1, max_length=64)
    text: str = Field(min_length=1, max_length=4000)
    char_start: int | None = Field(default=None, ge=0, le=10_000_000)
    char_end: int | None = Field(default=None, ge=0, le=10_000_000)

    @field_validator("doc_id")
    @classmethod
    def safe_doc_id(cls, value: str) -> str:
        return validate_fhir_id(value, field="doc_id")

    @property
    def grounded(self) -> bool:
        return self.char_start is not None and self.char_end is not None and self.char_end > self.char_start


class Finding(BaseModel):
    """One extracted statement, optionally linked to earlier findings."""

    finding_id: str = Field(min_length=1, max_length=64)
    kind: FindingKind
    content: str = Field(min_length=1, max_length=4000)
    why: str = Field(min_length=1, max_length=4000)
    day_offset: int | None = Field(default=None, ge=-3650, le=3650)
    evidence: list[EvidenceSpan] = Field(min_length=1)
    target_finding_ids: list[str] = Field(default_factory=list)

    @field_validator("finding_id")
    @classmethod
    def safe_finding_id(cls, value: str) -> str:
        return validate_fhir_id(value, field="finding_id")

    @field_validator("content", "why")
    @classmethod
    def non_blank_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text fields must not be blank")
        return value

    @field_validator("target_finding_ids")
    @classmethod
    def unique_targets(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("target_finding_ids must be unique")
        return value


class Assessment(BaseModel):
    """The decision-model verdict for one case."""

    grade: CDGrade | None = None
    candidate_grades: list[CDGrade] = Field(default_factory=list)
    why: str = Field(min_length=1, max_length=8000)
    missing_information: list[str] = Field(default_factory=list)

    @field_validator("why")
    @classmethod
    def non_blank_why(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("why must not be blank")
        return value

    @field_validator("candidate_grades")
    @classmethod
    def unique_candidates(cls, value: list[CDGrade]) -> list[CDGrade]:
        if len(value) != len(set(value)):
            raise ValueError("candidate_grades must be unique")
        return value

    @field_validator("missing_information")
    @classmethod
    def clean_missing_information(cls, value: list[str]) -> list[str]:
        cleaned = [item.strip() for item in value if item.strip()]
        return list(dict.fromkeys(cleaned))

    @model_validator(mode="after")
    def consistent(self) -> Assessment:
        if self.grade is not None and not self.candidate_grades:
            self.candidate_grades = [self.grade]
        if self.grade is not None and self.grade not in self.candidate_grades:
            raise ValueError("grade must be included in candidate_grades")
        if self.grade is None and not self.candidate_grades:
            raise ValueError("an unresolved grade requires candidate_grades")
        if self.grade is None and not self.missing_information:
            raise ValueError("an unresolved grade requires missing_information")
        return self


def validate_finding_chain(findings: list[Finding]) -> None:
    """Reject duplicate ids and links that are not to earlier findings."""
    seen: set[str] = set()
    for finding in findings:
        if finding.finding_id in seen:
            raise ValueError(f"duplicate finding_id: {finding.finding_id}")
        unknown = sorted(set(finding.target_finding_ids) - seen)
        if unknown:
            raise ValueError(
                f"{finding.finding_id} targets findings that are not earlier in the chain: {unknown}"
            )
        seen.add(finding.finding_id)


def validate_grade_support(grade: CDGrade | None, findings: list[Finding]) -> None:
    """A grade needs an event finding; grade 0 cannot contain one."""
    if grade is None:
        return
    kinds = {finding.kind for finding in findings}
    has_event = bool(kinds & {FindingKind.DEVIATION, FindingKind.INTERVENTION})
    if grade == CDGrade.NONE and has_event:
        raise ValueError("grade 0 cannot contain deviation or intervention findings")
    if grade != CDGrade.NONE and not has_event:
        raise ValueError("a non-zero grade requires a deviation or intervention finding")


class DocumentAnalysis(BaseModel):
    """One decision-model pass: the findings and the assessment derived from them."""

    findings: list[Finding] = Field(default_factory=list)
    assessment: Assessment

    @model_validator(mode="after")
    def acyclic_chain(self) -> DocumentAnalysis:
        validate_finding_chain(self.findings)
        validate_grade_support(self.assessment.grade, self.findings)
        return self


class QualityAssessment(BaseModel):
    assessment_id: str = Field(min_length=1, max_length=64)
    case_id: str = Field(min_length=1, max_length=64)
    version: int = Field(default=1, ge=1)
    status: Literal["preliminary", "final", "amended"]
    traffic_light: TrafficLight
    explanation_cs: str = Field(min_length=1, max_length=8000)
    grade: CDGrade | None = None
    candidate_set: tuple[CDGrade, ...] = ()
    cci: float | None = Field(default=None, ge=0, le=100)
    findings: list[Finding] = Field(default_factory=list)
    why: str = Field(default="", max_length=8000)
    missing_information: list[str] = Field(default_factory=list)
    signed_by: str | None = None
    original_ai_draft_id: str | None = None
    replaces_assessment_id: str | None = None

    @field_validator("assessment_id", "case_id")
    @classmethod
    def safe_ids(cls, value: str) -> str:
        return validate_fhir_id(value, field="quality assessment id")

    @model_validator(mode="after")
    def consistent(self) -> QualityAssessment:
        validate_finding_chain(self.findings)
        if self.grade is not None:
            if not self.candidate_set:
                self.candidate_set = (self.grade,)
            if self.grade not in self.candidate_set:
                raise ValueError("grade must be included in candidate_set")
        elif not self.candidate_set:
            raise ValueError("an unresolved grade requires candidate_set")
        if self.grade is None and not self.missing_information:
            raise ValueError("an unresolved grade requires missing_information")
        validate_grade_support(self.grade, self.findings)
        return self

    @computed_field
    @property
    def ungrounded_evidence(self) -> bool:
        """True when at least one citation has no resolved source offset."""
        return any(not span.grounded for finding in self.findings for span in finding.evidence)


__all__ = [
    "Assessment",
    "CDGrade",
    "DocumentAnalysis",
    "EvidenceSpan",
    "Finding",
    "FindingKind",
    "QualityAssessment",
    "TrafficLight",
    "validate_fhir_id",
    "validate_finding_chain",
    "validate_grade_support",
]
