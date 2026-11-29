"""Deterministic case-level verdict: model analysis reconciled with the structural floor.

Pure and in-process. The decision model's per-event assessments and the structural pre-check
are the only inputs; no documents, no I/O, no Pydantic construction. The service renders the
returned verdict into a `QualityAssessment`.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import (
    EVENT_FINDING_KINDS,
    CaseAnalysis,
    CDGrade,
    StructuralCheck,
    StructuralEvidence,
    TrafficLight,
    grade_rank,
    overall_grade,
)
from .structural import StructuralResult


@dataclass(frozen=True)
class Reconciliation:
    """The case-level grade, candidates, warnings and traffic light for one analysis."""

    grade: CDGrade | None
    candidates: tuple[CDGrade, ...]
    resolved_grades: tuple[CDGrade, ...]
    missing_information: tuple[str, ...]
    structural_note_cs: str
    structural_check: StructuralCheck
    traffic_light: TrafficLight


def reconcile(*, analysis: CaseAnalysis, structural: StructuralResult) -> Reconciliation:
    """Reconcile the model's per-event verdicts with the deterministic structural floor.

    The floor may raise or challenge the model's grade, never lower it. A raised floor needs an
    event finding to attach to; without one it becomes a candidate plus missing information,
    which forces a clinician to look instead of inventing a grade.
    """
    events = analysis.events
    case_grade = overall_grade(events)
    structural_rank = structural.rank
    model_rank = grade_rank(case_grade)
    has_event_finding = any(finding.kind in EVENT_FINDING_KINDS for finding in analysis.findings)
    structural_note = ""
    grade_out: CDGrade | None = case_grade
    if structural_rank > model_rank:
        grade_out = CDGrade(structural.grade) if has_event_finding else None
        structural_note = (
            f"Strukturální kontrola z dokumentace: {structural.grade} "
            f"({structural.rule}; {structural.hits[0].doc_id if structural.hits else '—'})."
        )
    elif structural_rank < model_rank:
        structural_note = (
            f"Strukturální kontrola podporuje pouze {structural.grade} ({structural.rule}); "
            f"model uvádí {case_grade.value if case_grade else '?'}."
        )
    if any(event.assessment.grade is None for event in events) and structural_rank <= model_rank:
        # The model left the case unresolved; do not smuggle its placeholder NONE into candidates.
        grade_out = None

    structural_check = StructuralCheck(
        grade=structural.grade,
        rule=structural.rule,
        evidence=[StructuralEvidence.model_validate(hit) for hit in structural.evidence()],
        agrees_with_model=structural_rank == model_rank,
        note_cs=structural_note,
    )
    missing = sorted({item for event in events for item in event.assessment.missing_information})
    if structural_note and grade_out is None:
        missing = sorted({*missing, structural_note})

    resolved: list[CDGrade] = []
    for event in events:
        grade = event.assessment.grade
        if grade is not None:
            resolved.append(grade)

    # Candidate set: union of per-event candidate sets when any event is ambiguous.
    ambiguous = any(
        event.assessment.grade is None or len(event.assessment.candidate_grades) > 1 for event in events
    )
    if ambiguous:
        candidates = tuple(
            sorted(
                {candidate for event in events for candidate in event.assessment.candidate_grades},
                key=grade_rank,
            )
        )
    else:
        candidates = (case_grade,)
    if grade_out is not None:
        candidates = tuple(sorted({*candidates, grade_out}, key=grade_rank))
    elif structural_rank > model_rank:
        # No event finding to attach it to, so the structural grade becomes a candidate.
        candidates = tuple(sorted({*candidates, CDGrade(structural.grade)}, key=grade_rank))

    # One unresolved event suppresses the published case grade, even when the structural floor
    # raised it: the clinician must resolve the event before a case-level grade is asserted.
    unresolved = any(event.assessment.grade is None for event in events) or grade_out is None
    traffic_light: TrafficLight = "Yellow" if ambiguous or missing else "Red"
    return Reconciliation(
        grade=None if unresolved else grade_out,
        candidates=candidates,
        resolved_grades=tuple(resolved),
        missing_information=tuple(missing),
        structural_note_cs=structural_note,
        structural_check=structural_check,
        traffic_light=traffic_light,
    )


__all__ = ["Reconciliation", "reconcile"]
