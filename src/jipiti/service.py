"""Quality-assessment workflow and clinician-owned immutable revisions."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

from .decision import DecisionModel, DecisionModelError, DecisionModelUnavailable
from .grading import cci
from .models import (
    CDGrade,
    FindingKind,
    FindingReview,
    FindingReviewDecision,
    FindingTriage,
    QualityAssessment,
    validate_fhir_id,
)


class FindingReviewInput(BaseModel):
    """The clinician's decision for one finding, before the service stamps identity and time."""

    finding_id: str = Field(min_length=1, max_length=64)
    decision: FindingReviewDecision
    comment: str = Field(default="", max_length=4000)

    @field_validator("finding_id")
    @classmethod
    def safe_finding_id(cls, value: str) -> str:
        return validate_fhir_id(value, field="finding_id")

    @field_validator("comment")
    @classmethod
    def clean_comment(cls, value: str) -> str:
        return value.strip()

    @model_validator(mode="after")
    def decision_needs_a_reason(self) -> FindingReviewInput:
        if self.decision != FindingReviewDecision.CONFIRMED and not self.comment:
            raise ValueError("dismissed and needs_information reviews require a comment")
        return self


class ClinicianSignOff(BaseModel):
    action: Literal["select", "correct", "amend"]
    practitioner: str = Field(pattern=r"^Practitioner/[A-Za-z0-9][A-Za-z0-9.-]{0,63}$")
    grade: CDGrade | None = None
    comment_cs: str = Field(default="", max_length=4000)
    finding_reviews: list[FindingReviewInput] = Field(default_factory=list)

    @field_validator("practitioner")
    @classmethod
    def safe_practitioner(cls, value: str) -> str:
        prefix, _, identifier = value.partition("/")
        validate_fhir_id(identifier, field="practitioner")
        return f"{prefix}/{identifier}"


def assessment_id(case_id: str, version: int, status: str, *, draft_key: str | None = None) -> str:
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
        verdict = analysis.assessment
        candidates = tuple(verdict.candidate_grades) or (
            (verdict.grade,) if verdict.grade is not None else ()
        )
        if verdict.grade is None and not candidates:
            raise ValueError("Rozhodovací model nevrátil stupeň ani kandidátní množinu.")
        ambiguous = len(candidates) > 1 or verdict.grade is None or bool(verdict.missing_information)
        traffic = "Yellow" if ambiguous else "Red"
        ungrounded = any(not span.grounded for finding in analysis.findings for span in finding.evidence)
        # Put hard warnings first so a very long model rationale cannot truncate them.
        explanation = []
        if verdict.missing_information:
            explanation.append("Chybí: " + "; ".join(verdict.missing_information))
        if ungrounded:
            explanation.append("Některé citace nebylo možné ověřit; zjištění jsou označena jako neukotvená.")
        if traffic == "Yellow":
            explanation.append(
                "Vyberte jednu z kandidátních hodnot po doplnění chybějícího klinického rozlišovacího údaje."
            )
        else:
            explanation.append(
                "Kalibrovaný model není nastaven; automatické potvrzení je bezpečně zakázáno. "
                "Vyžadována klinická kontrola."
            )
        explanation.append(verdict.why[:6000])
        draft_key = hashlib.sha256(analysis.model_dump_json().encode("utf-8")).hexdigest()[:8]
        try:
            return QualityAssessment(
                assessment_id=assessment_id(case.episode_id, 1, "preliminary", draft_key=draft_key),
                case_id=case.episode_id,
                status="preliminary",
                traffic_light=traffic,
                explanation_cs=" ".join(explanation),
                grade=verdict.grade,
                candidate_set=candidates,
                cci=cci([verdict.grade]) if verdict.grade is not None else None,
                findings=analysis.findings,
                why=verdict.why,
                missing_information=verdict.missing_information,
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

    findings_by_id = {finding.finding_id: finding for finding in previous.findings}
    input_ids = [review.finding_id for review in signoff.finding_reviews]
    if len(input_ids) != len(set(input_ids)):
        raise ValueError("Každé zjištění lze zkontrolovat jen jednou.")
    unknown = sorted(set(input_ids) - set(findings_by_id))
    if unknown:
        raise ValueError(f"Kontrola odkazuje na neznámá zjištění: {', '.join(unknown)}.")

    reviews = {review.finding_id: review for review in previous.finding_reviews}
    reviewed_at = datetime.now(UTC)
    for review in signoff.finding_reviews:
        reviews[review.finding_id] = FindingReview(
            finding_id=review.finding_id,
            decision=review.decision,
            comment=review.comment,
            practitioner=signoff.practitioner,
            reviewed_at=reviewed_at,
        )
    missing_reviews = sorted(
        finding.finding_id
        for finding in previous.findings
        if finding.triage == FindingTriage.YELLOW
        and finding.kind != FindingKind.CONTEXT
        and finding.finding_id not in reviews
    )
    if missing_reviews:
        raise ValueError("Nejistá zjištění vyžadují rozhodnutí: " + ", ".join(missing_reviews) + ".")
    ordered_reviews = [
        reviews[finding.finding_id] for finding in previous.findings if finding.finding_id in reviews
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
            "missing_information": [],
            "finding_reviews": ordered_reviews,
            "signed_by": signoff.practitioner,
            "original_ai_draft_id": previous.original_ai_draft_id or previous.assessment_id,
            "replaces_assessment_id": previous.assessment_id,
        }
    )


__all__ = [
    "AssessmentService",
    "ClinicianSignOff",
    "FindingReviewInput",
    "assessment_id",
    "revise_assessment",
]
