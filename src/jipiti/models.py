"""Shared domain contracts. Identifiers exclude names and direct patient identifiers."""

from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Literal, Protocol

from pydantic import BaseModel, Field, computed_field, field_validator, model_validator
from pydantic.json_schema import SkipJsonSchema

FHIR_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]{0,63}$")


def validate_fhir_id(value: str, *, field: str = "id") -> str:
    """Reject path-like and other non-FHIR ids instead of writing them into references."""
    if not FHIR_ID_RE.fullmatch(value) or ".." in value:
        raise ValueError(f"{field} must be a FHIR-safe id")
    return value


class ClinicalDocument(Protocol):
    """The document shape the assessment pipeline depends on.

    `ingestion.ParsedDocument` satisfies it structurally; tests may use simpler fakes with the
    same attributes.
    """

    doc_id: str
    typ_dokumentu: str
    day_offset: int
    content: str
    retrieve_failed: bool
    is_duplicate: bool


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
AssessmentStatus = Literal["preliminary", "final", "amended"]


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


GRADE_ORDER: tuple[CDGrade, ...] = (
    CDGrade.NONE,
    CDGrade.I,
    CDGrade.II,
    CDGrade.IIIA,
    CDGrade.IIIB,
    CDGrade.IVA,
    CDGrade.IVB,
    CDGrade.V,
)
"""Canonical Clavien-Dindo severity ordering, least to most severe."""

EVENT_FINDING_KINDS: frozenset[FindingKind] = frozenset({FindingKind.DEVIATION, FindingKind.INTERVENTION})
"""The finding kinds that constitute a complication event."""


def grade_rank(grade: CDGrade) -> int:
    """Return the position of a grade in the canonical severity order."""
    return GRADE_ORDER.index(grade)


def has_ungrounded_evidence(findings: list[Finding]) -> bool:
    """True when at least one citation has no resolved source offset."""
    return any(not span.grounded for finding in findings for span in finding.evidence)


class DecisionVerdict(BaseModel):
    """What a typed-decision model returned for one event: no prose, only choices."""

    model_id: str = Field(min_length=1, max_length=200)
    choice: CDGrade | None = None
    candidates: list[CDGrade] = Field(default_factory=list)
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    probabilities: dict[str, float] = Field(default_factory=dict)


class EventReviewDecision(StrEnum):
    """The clinician's acknowledgment of one AI complication-event suggestion."""

    CONFIRMED = "confirmed"
    DISMISSED = "dismissed"
    NEEDS_INFORMATION = "needs_information"


class EventReview(BaseModel):
    """A clinician's auditable decision about one event. It never mutates the AI draft."""

    event_id: str = Field(min_length=1, max_length=64)
    decision: EventReviewDecision
    grade: CDGrade | None = None
    comment: str = Field(default="", max_length=4000)
    practitioner: str = Field(pattern=r"^Practitioner/[A-Za-z0-9][A-Za-z0-9.-]{0,63}$")
    reviewed_at: datetime

    @field_validator("event_id")
    @classmethod
    def safe_event_id(cls, value: str) -> str:
        return validate_fhir_id(value, field="event_id")

    @field_validator("practitioner")
    @classmethod
    def safe_practitioner(cls, value: str) -> str:
        _, _, identifier = value.partition("/")
        validate_fhir_id(identifier, field="practitioner")
        return f"Practitioner/{identifier}"

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def decision_needs_a_reason(self) -> EventReview:
        if self.decision != EventReviewDecision.CONFIRMED and not self.comment:
            raise ValueError("dismissed and needs_information reviews require a comment")
        return self


class Assessment(BaseModel):
    """The decision-model verdict for one complication event."""

    grade: CDGrade | None = None
    candidate_grades: list[CDGrade] = Field(default_factory=list)
    why: str = Field(min_length=1, max_length=8000)
    missing_information: list[str] = Field(default_factory=list)
    # Kept off the JSON schema: only a decision head fills it, never the model being asked.
    decision: SkipJsonSchema[DecisionVerdict | None] = None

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
    has_event = bool(kinds & EVENT_FINDING_KINDS)
    if grade == CDGrade.NONE and has_event:
        raise ValueError("grade 0 cannot contain deviation or intervention findings")
    if grade != CDGrade.NONE and not has_event:
        raise ValueError("a non-zero grade requires a deviation or intervention finding")


class FindingsOnly(BaseModel):
    """Extraction-stage output: findings without any grade."""

    findings: list[Finding] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_chain(self) -> FindingsOnly:
        validate_finding_chain(self.findings)
        return self


class EventAssessment(BaseModel):
    """One complication event: its findings and the decision-model verdict for it."""

    event_id: str = Field(min_length=1, max_length=64)
    finding_ids: list[str] = Field(min_length=1)
    assessment: Assessment

    @field_validator("event_id")
    @classmethod
    def safe_event_id(cls, value: str) -> str:
        return validate_fhir_id(value, field="event_id")

    @field_validator("finding_ids")
    @classmethod
    def unique_findings(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("finding_ids must be unique")
        return value


def event_needs_review(event: EventAssessment) -> bool:
    """An event is open when its grade or evidence leaves a clinical choice."""
    return (
        event.assessment.grade is None
        or len(event.assessment.candidate_grades) > 1
        or bool(event.assessment.missing_information)
    )


class RagPrecedent(BaseModel):
    """One clinician-verified precedent retrieved from IRIS vector search during Stage 2."""

    precedent_id: str = Field(min_length=1, max_length=128)
    case_id: str = Field(min_length=1, max_length=64)
    event_id: str = Field(default="CASE", max_length=64)
    similarity: float = Field(ge=-1.0, le=1.0)
    decision: str
    ai_grade: str | None = None
    clinician_grade: str | None = None
    comment: str = Field(default="", max_length=4000)
    event_summary: str = Field(default="", max_length=2000)


class CaseAnalysis(BaseModel):
    """Extraction for one case: findings plus assembled, per-event assessments."""

    findings: list[Finding] = Field(default_factory=list)
    events: list[EventAssessment] = Field(default_factory=list)
    rag_precedents: list[RagPrecedent] = Field(default_factory=list)

    @model_validator(mode="after")
    def consistent_events(self) -> CaseAnalysis:
        validate_finding_chain(self.findings)
        known = {f.finding_id for f in self.findings}
        seen: set[str] = set()
        for event in self.events:
            if event.event_id in seen:
                raise ValueError(f"duplicate event_id: {event.event_id}")
            seen.add(event.event_id)
            unknown = sorted(set(event.finding_ids) - known)
            if unknown:
                raise ValueError(f"{event.event_id} references unknown findings: {unknown}")
        if not self.events:
            # events.py builds on these contracts; import lazily to avoid a module cycle.
            from .events import assemble_events

            implied = assemble_events(self.findings)
            if implied:
                raise ValueError(f"findings imply {len(implied)} event(s) but events is empty")
        return self


def overall_grade(events: list[EventAssessment]) -> CDGrade:
    """Clavien-Dindo case grade: the highest grade across events, or 0 when no event has one."""
    grades = [e.assessment.grade for e in events if e.assessment.grade is not None]
    if not grades:
        return CDGrade.NONE
    return max(grades, key=grade_rank)


class StructuralEvidence(BaseModel):
    """One document quote that fixed the structural floor."""

    doc_id: str = ""
    quote: str = Field(default="", max_length=400)
    rule: str = ""
    grade: str = ""


class StructuralCheck(BaseModel):
    """Deterministic floor from unambiguous structure. Not a grader, and it never lowers a grade."""

    grade: str
    rule: str
    evidence: list[StructuralEvidence] = Field(default_factory=list)
    agrees_with_model: bool = True
    note_cs: str = ""


class ModelProvenance(BaseModel):
    """Which model and prompt produced an assessment. Never holds credentials."""

    model_id: str = Field(min_length=1, max_length=200)
    decision_model_id: str = Field(default="", max_length=200)
    structured_output: str = Field(default="", max_length=32)
    prompt_fingerprint: str = Field(min_length=1, max_length=64)
    endpoint: str = Field(default="", max_length=200)
    provider: str = Field(default="openai-compatible", max_length=64)


class QualityAssessment(BaseModel):
    assessment_id: str = Field(min_length=1, max_length=64)
    case_id: str = Field(min_length=1, max_length=64)
    version: int = Field(default=1, ge=1)
    status: AssessmentStatus
    traffic_light: TrafficLight
    explanation_cs: str = Field(min_length=1, max_length=8000)
    grade: CDGrade | None = None
    candidate_set: tuple[CDGrade, ...] = ()
    cci: float | None = Field(default=None, ge=0, le=100)
    findings: list[Finding] = Field(default_factory=list)
    events: list[EventAssessment] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    why: str = Field(default="", max_length=8000)
    structural_check: StructuralCheck | None = None
    provenance: ModelProvenance | None = None
    event_reviews: list[EventReview] = Field(default_factory=list)
    rag_precedents: list[RagPrecedent] = Field(default_factory=list)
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
        if self.events:
            covered = [finding_id for event in self.events for finding_id in event.finding_ids]
            if len(covered) != len(set(covered)):
                raise ValueError("events must not share findings")
            expected = {
                finding.finding_id for finding in self.findings if finding.kind in EVENT_FINDING_KINDS
            }
            if set(covered) != expected:
                raise ValueError("events must cover exactly the deviation and intervention findings")
        review_ids = [review.event_id for review in self.event_reviews]
        if len(review_ids) != len(set(review_ids)):
            raise ValueError("event_reviews must have unique event ids")
        if self.events:
            unknown = set(review_ids) - {event.event_id for event in self.events}
            if unknown:
                raise ValueError(f"event_reviews reference unknown events: {sorted(unknown)}")
        return self

    @computed_field
    @property
    def ungrounded_evidence(self) -> bool:
        """True when at least one citation has no resolved source offset."""
        return has_ungrounded_evidence(self.findings)


class CaseSummary(BaseModel):
    """Small payload for the review worklist; it never carries clinical document text."""

    case_id: str
    status: Literal["preliminary", "final", "amended"]
    traffic_light: TrafficLight
    grade: CDGrade | None = None
    candidate_set: tuple[CDGrade, ...] = ()
    cci: float | None = None
    version: int
    signed_by: str | None = None
    finding_count: int = 0
    event_count: int = 0
    open_review_count: int = 0
    missing_information_count: int = 0
    ungrounded_evidence: bool = False

    @classmethod
    def from_assessment(cls, assessment: QualityAssessment) -> CaseSummary:
        reviewed = {review.event_id for review in assessment.event_reviews}
        open_reviews = (
            0
            if assessment.status != "preliminary"
            else sum(
                1
                for event in assessment.events
                if event_needs_review(event) and event.event_id not in reviewed
            )
        )
        return cls(
            case_id=assessment.case_id,
            status=assessment.status,
            traffic_light=assessment.traffic_light,
            grade=assessment.grade,
            candidate_set=assessment.candidate_set,
            cci=assessment.cci,
            version=assessment.version,
            signed_by=assessment.signed_by,
            finding_count=len(assessment.findings),
            event_count=len(assessment.events),
            open_review_count=open_reviews,
            missing_information_count=len(assessment.missing_information),
            ungrounded_evidence=assessment.ungrounded_evidence,
        )


__all__ = [
    "EVENT_FINDING_KINDS",
    "GRADE_ORDER",
    "Assessment",
    "AssessmentStatus",
    "CDGrade",
    "CaseAnalysis",
    "CaseSummary",
    "ClinicalDocument",
    "DecisionVerdict",
    "EventAssessment",
    "EventReview",
    "EventReviewDecision",
    "EvidenceSpan",
    "Finding",
    "FindingKind",
    "FindingsOnly",
    "ModelProvenance",
    "QualityAssessment",
    "RagPrecedent",
    "TrafficLight",
    "event_needs_review",
    "grade_rank",
    "has_ungrounded_evidence",
    "overall_grade",
    "validate_fhir_id",
    "validate_finding_chain",
    "validate_grade_support",
]
