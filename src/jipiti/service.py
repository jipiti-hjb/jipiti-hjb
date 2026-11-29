"""Quality-assessment workflow and clinician-owned immutable revisions."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .decision import DecisionModel, DecisionModelError, DecisionModelUnavailable
from .grading import cci
from .models import (
    AssessmentStatus,
    CDGrade,
    EventReview,
    EventReviewDecision,
    QualityAssessment,
    event_needs_review,
    grade_rank,
    has_ungrounded_evidence,
    overall_grade,
    validate_fhir_id,
)


class EventReviewInput(BaseModel):
    """The clinician's decision for one event, before the service stamps identity and time."""

    event_id: str = Field(min_length=1, max_length=64)
    decision: EventReviewDecision
    grade: CDGrade | None = None
    comment: str = Field(default="", max_length=4000)

    @field_validator("event_id")
    @classmethod
    def safe_event_id(cls, value: str) -> str:
        return validate_fhir_id(value, field="event_id")

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def decision_needs_a_reason(self) -> EventReviewInput:
        if self.decision != EventReviewDecision.CONFIRMED and not self.comment:
            raise ValueError("dismissed and needs_information reviews require a comment")
        return self


class ClinicianSignOff(BaseModel):
    action: Literal["select", "correct", "amend"]
    practitioner: str = Field(pattern=r"^Practitioner/[A-Za-z0-9][A-Za-z0-9.-]{0,63}$")
    grade: CDGrade | None = None
    comment_cs: str = Field(default="", max_length=4000)
    event_reviews: list[EventReviewInput] = Field(default_factory=list)

    @field_validator("practitioner")
    @classmethod
    def safe_practitioner(cls, value: str) -> str:
        prefix, _, identifier = value.partition("/")
        validate_fhir_id(identifier, field="practitioner")
        return f"{prefix}/{identifier}"


def assessment_id(
    case_id: str, version: int, status: AssessmentStatus, *, draft_key: str | None = None
) -> str:
    """Build a FHIR-safe id that stays within the 64-character resource limit."""
    suffix = f"-qa-{draft_key}-{status}" if draft_key else f"-qa-v{version}-{status}"
    prefix = case_id
    if len(prefix) + len(suffix) > 64:
        digest = hashlib.sha256(case_id.encode("utf-8")).hexdigest()[:12]
        prefix = f"{case_id[: 64 - len(suffix) - 13].rstrip('-')}-{digest}"
    return f"{prefix}{suffix}"


class AssessmentService:
    def __init__(self, *, decision_model: DecisionModel | None = None):
        self.decision_model = decision_model

    def assess(self, case: Any) -> QualityAssessment:
        if self.decision_model is None:
            raise DecisionModelUnavailable(
                "Rozhodovací model není nakonfigurován. Nastavte JIPITI_AGENT_BASE, "
                "JIPITI_AGENT_KEY a JIPITI_AGENT_MODEL; bez modelu se stupeň nevymýšlí."
            )
        validate_fhir_id(case.episode_id, field="case_id")
        documents = [
            document
            for document in case.documents
            if not getattr(document, "retrieve_failed", False)
            and not getattr(document, "is_duplicate", False)
        ]
        if not documents:
            raise ValueError("Případ neobsahuje žádné použitelné dokumenty.")
        analysis = self.decision_model.analyze(documents)
        events = analysis.events
        case_grade = overall_grade(events)
        missing = sorted({item for event in events for item in event.assessment.missing_information})
        resolved_grades = [event.assessment.grade for event in events if event.assessment.grade]
        # Candidate set: union of per-event candidate sets when any event is ambiguous.
        ambiguous = any(
            event.assessment.grade is None or len(event.assessment.candidate_grades) > 1 for event in events
        )
        if ambiguous:
            candidates = tuple(
                sorted(
                    {c for event in events for c in event.assessment.candidate_grades},
                    key=grade_rank,
                )
            )
        else:
            candidates = (case_grade,)
        unresolved = any(event.assessment.grade is None for event in events)
        traffic = "Yellow" if ambiguous or missing else "Red"
        ungrounded = has_ungrounded_evidence(analysis.findings)
        # Put hard warnings first so a very long model rationale cannot truncate them.
        explanation = []
        if missing:
            explanation.append("Chybí: " + "; ".join(missing))
        if ungrounded:
            explanation.append("Některé citace nebylo možné ověřit; zjištění jsou označena jako neukotvená.")
        if len(events) > 1:
            summary = "; ".join(
                f"{event.event_id}={event.assessment.grade.value if event.assessment.grade else '?'}"
                for event in events
            )
            explanation.append(f"Eventy: {summary}. Celkový stupeň je maximum přes eventy.")
        if traffic == "Yellow":
            explanation.append(
                "Vyberte jednu z kandidátních hodnot po doplnění chybějícího klinického rozlišovacího údaje."
            )
        else:
            explanation.append(
                "Kalibrovaný model není nastaven; automatické potvrzení je bezpečně zakázáno. "
                "Vyžadována klinická kontrola."
            )
        why = (
            " ".join(f"{event.event_id}: {event.assessment.why}" for event in events)
            or "Bez pooperační komplikace."
        )
        why = why[:7500]
        explanation.append(why)
        draft_key = hashlib.sha256(analysis.model_dump_json().encode("utf-8")).hexdigest()[:8]
        try:
            return QualityAssessment(
                assessment_id=assessment_id(case.episode_id, 1, "preliminary", draft_key=draft_key),
                case_id=case.episode_id,
                status="preliminary",
                traffic_light=traffic,
                explanation_cs=" ".join(explanation),
                grade=case_grade if not unresolved else None,
                candidate_set=candidates,
                cci=cci(resolved_grades) if resolved_grades else None,
                findings=analysis.findings,
                events=events,
                missing_information=missing,
            )
        except ValidationError as error:
            raise DecisionModelError("Model output could not form a valid Quality Assessment.") from error


def revise_assessment(previous: QualityAssessment, signoff: ClinicianSignOff) -> QualityAssessment:
    if signoff.action == "select":
        if signoff.grade is None or signoff.grade not in previous.candidate_set:
            raise ValueError("Vybraný stupeň musí pocházet z kandidátní množiny.")
        grade = signoff.grade
        action_text = f"Lékař vybral stupeň {grade.value} z kandidátní množiny."
    else:
        if signoff.action == "amend" and previous.status == "preliminary":
            raise ValueError("Nejprve musí lékař převzít návrh AI.")
        if signoff.grade is None:
            raise ValueError("Manuální korekce vyžaduje cílový stupeň.")
        grade = signoff.grade
        action_text = f"Lékař opravil stupeň na {grade.value}."
    if previous.ungrounded_evidence and not signoff.comment_cs.strip():
        raise ValueError("Neukotvené citace vyžadují při převzetí klinický komentář.")

    known_events = {event.event_id: event for event in previous.events}
    input_ids = [review.event_id for review in signoff.event_reviews]
    if len(input_ids) != len(set(input_ids)):
        raise ValueError("Každou událost lze zkontrolovat jen jednou.")
    unknown = sorted(set(input_ids) - set(known_events))
    if unknown:
        raise ValueError(f"Kontrola odkazuje na neznámé události: {', '.join(unknown)}.")

    reviews = {review.event_id: review for review in previous.event_reviews}
    reviewed_at = datetime.now(UTC)
    for review in signoff.event_reviews:
        reviews[review.event_id] = EventReview(
            event_id=review.event_id,
            decision=review.decision,
            grade=review.grade,
            comment=review.comment,
            practitioner=signoff.practitioner,
            reviewed_at=reviewed_at,
        )
    missing_reviews = sorted(
        event.event_id
        for event in previous.events
        if event_needs_review(event) and event.event_id not in reviews
    )
    if missing_reviews:
        raise ValueError("Události vyžadují rozhodnutí: " + ", ".join(missing_reviews) + ".")
    ordered_reviews = [
        *[review for review in previous.event_reviews if review.event_id in reviews],
        *[
            reviews[event.event_id]
            for event in previous.events
            if event.event_id in reviews
            and event.event_id not in {review.event_id for review in previous.event_reviews}
        ],
    ]

    version = previous.version + 1
    status = "final" if previous.status == "preliminary" else "amended"
    return previous.model_copy(
        update={
            "assessment_id": assessment_id(previous.case_id, version, status),
            "version": version,
            "status": status,
            "traffic_light": "Green",
            "explanation_cs": signoff.comment_cs.strip() or action_text,
            "grade": grade,
            "candidate_set": (grade,),
            "cci": cci([grade]),
            # Per-event grades are AI reasoning, preserved in the immutable draft. The
            # clinician-owned version carries the case-level grade only, so clear the
            # event verdicts instead of returning ones that contradict it.
            "events": [],
            "missing_information": [],
            "event_reviews": ordered_reviews,
            "signed_by": signoff.practitioner,
            "original_ai_draft_id": previous.original_ai_draft_id or previous.assessment_id,
            "replaces_assessment_id": previous.assessment_id,
        }
    )


__all__ = [
    "AssessmentService",
    "ClinicianSignOff",
    "EventReviewInput",
    "assessment_id",
    "revise_assessment",
]
