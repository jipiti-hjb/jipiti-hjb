"""Vertical quality-assessment workflow and clinician-owned immutable revisions."""

from __future__ import annotations
import hashlib
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from .extraction import extract_dual_perspectives
from .grading import aggregate_grades, cci, grade_event
from .models import CDGrade, GRADE_RANK, CandidateEvent, EvidenceSpan, QualityAssessment
from .triage import TriageFeatures


class ClinicianSignOff(BaseModel):
    action: Literal["confirm", "select", "correct", "amend"]
    practitioner: str = Field(pattern=r"^Practitioner/[A-Za-z0-9.-]{1,63}$")
    grade: CDGrade | None = None
    comment_cs: str = Field(default="", max_length=4000)
    event_grades: dict[str, CDGrade] = Field(default_factory=dict)

    @field_validator("event_grades")
    @classmethod
    def valid_events(cls, value):
        if any(not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", event_id) for event_id in value):
            raise ValueError("Neplatný identifikátor události.")
        return value


def collapse_cascades(candidates: list[CandidateEvent]) -> list[CandidateEvent]:
    """One independent cascade is represented once at its most invasive intervention."""
    unique = {event.event_id: event for event in candidates}
    groups: dict[str, list[CandidateEvent]] = {}
    for event in unique.values():
        key = event.causal_group or "deviation"
        groups.setdefault(key, []).append(event)
    collapsed = []
    for key, events in sorted(groups.items(), key=lambda item: min(e.day_offset for e in item[1])):
        first = events[0]
        event_id = "EV-" + hashlib.sha256(key.encode()).hexdigest()[:20]
        evidence: list[EvidenceSpan] = []
        seen = set()
        for event in events:
            for span in event.evidence:
                marker = (span.doc_id, span.char_start, span.char_end, span.text)
                if marker not in seen:
                    evidence.append(span)
                    seen.add(marker)
        collapsed.append(first.model_copy(update={
            "event_id": event_id, "deviation": first.deviation,
            "interventions": [intervention for event in events for intervention in event.interventions],
            "evidence": evidence, "perspective": "both",
        }))
    return collapsed


class AssessmentService:
    def __init__(self, *, triage: Any | None = None):
        self.triage = triage

    def assess(self, case: Any) -> QualityAssessment:
        extraction = extract_dual_perspectives(case.documents)
        # Missing discharge-summary evidence is an explicit signal, not a reason to retry/drop it.
        candidates = collapse_cascades([*extraction.full_events, *extraction.masked_events])
        events = [grade_event(event) for event in candidates]
        if not extraction.passes_agree:
            for event in events:
                if event.grade == CDGrade.I and not any(i.category != "none" for i in event.interventions):
                    event.candidate_set = (CDGrade.NONE, CDGrade.I)
        grades = aggregate_grades(events)
        original_ai_id = f"{case.episode_id}-qa-v1-preliminary"
        explanation = [extraction.explanation_cs]
        explanation.extend(event.rule_reason for event in events if event.candidate_set and len(event.candidate_set) > 1)
        ungrounded = sum(not span.grounded for event in events for span in event.evidence)
        if ungrounded:
            explanation.append(f"Nalezeno {ungrounded} důkazů bez jednoznačného mapování offsetů; událost nebyla odstraněna.")
        probability, conformal, traffic = None, None, None
        if self.triage is not None:
            def perspective_grade(candidates):
                perspective_grades = aggregate_grades([grade_event(event) for event in collapse_cascades(candidates)])
                return perspective_grades[-1].value

            grade_distribution = {grade.value: 0.0 for grade in CDGrade}
            for grade in grades:
                grade_distribution[grade.value] = 1.0 / len(grades)
            outcome = self.triage.predict(
                TriageFeatures(
                    dual_perspective_agreement=float(extraction.passes_agree),
                    ungrounded_evidence_count=ungrounded,
                    unknown_anesthesia_count=sum(i.category == "procedure" and i.anesthesia == "UNKNOWN" for event in events for i in event.interventions),
                    extracted_event_count=len(events),
                ),
                candidate_grade=grades[-1].value,
                candidate_set=tuple(grade.value for grade in grades),
                pass_a_grade=perspective_grade(extraction.full_events),
                pass_b_grade=perspective_grade(extraction.masked_events),
                # The high-recall false-negative safety-net model is not fitted in this increment.
                safety_net_agrees=False,
                grade_probabilities=grade_distribution,
            )
            probability = getattr(outcome, "correctness_probability", getattr(outcome, "probability", None))
            conformal = getattr(outcome, "conformal_cluster", None)
            traffic = getattr(outcome, "traffic_light", None)
            reason = getattr(outcome, "explanation_cs", getattr(outcome, "reason_cs", ""))
            if reason:
                explanation.append(reason)
        if traffic is None:
            if len(grades) > 1:
                traffic = "Yellow"
                explanation.append("Vyberte jednu z kandidátních hodnot po doplnění chybějícího klinického rozlišovacího údaje.")
            else:
                traffic = "Red"
                explanation.append("Kalibrovaný model není nastaven; automatické potvrzení je bezpečně zakázáno. Vyžadována klinická kontrola.")
        return QualityAssessment(
            assessment_id=original_ai_id, case_id=case.episode_id, status="preliminary",
            traffic_light=traffic, explanation_cs=" ".join(explanation),
            grade=grades[-1], candidate_set=grades, events=events,
            cci=cci([event.grade for event in events if event.grade]),
            correctness_probability=probability, conformal_cluster=conformal,
        )


def revise_assessment(previous: QualityAssessment, signoff: ClinicianSignOff) -> QualityAssessment:
    if signoff.action == "confirm":
        if previous.traffic_light == "Yellow":
            raise ValueError("U kandidátní množiny je nutné vybrat stupeň, nikoliv pouze potvrdit.")
        if previous.traffic_light == "Red":
            raise ValueError("Stav Red vyžaduje manuální klinické řešení pomocí correct.")
        grade = previous.grade
    elif signoff.action == "select":
        if len(previous.candidate_set) <= 1 or signoff.grade not in previous.candidate_set:
            raise ValueError("Vybraný stupeň musí pocházet z kandidátní množiny.")
        grade = signoff.grade
    else:
        if signoff.action == "amend" and previous.status == "preliminary":
            raise ValueError("Nejprve musí lékař převzít návrh AI.")
        if signoff.grade is None:
            raise ValueError("Manuální korekce vyžaduje cílový stupeň.")
        grade = signoff.grade
    known_events = {event.event_id for event in previous.events}
    if set(signoff.event_grades) - known_events:
        raise ValueError("Předán neexistující identifikátor události.")
    events = []
    for event in previous.events:
        selected = signoff.event_grades.get(event.event_id)
        if signoff.action == "select" and len(event.candidate_set) > 1 and selected is None:
            if grade in event.candidate_set:
                selected = grade
            else:
                raise ValueError("Více nejednoznačných událostí vyžaduje explicitní výběr stupně pro každou událost.")
        if selected is None and signoff.action in {"correct", "amend"} and grade is not None and event.grade is not None and GRADE_RANK[event.grade] > GRADE_RANK[grade]:
            selected = grade
        if selected is not None:
            if signoff.action == "select" and selected not in event.candidate_set:
                raise ValueError("Stupeň události musí být z její kandidátní množiny.")
            event = event.model_copy(update={"grade": selected, "candidate_set": (selected,)})
        events.append(event)
    original_id = previous.original_ai_draft_id or previous.assessment_id
    version = previous.version + 1
    status = "final" if previous.status == "preliminary" else "amended"
    explanation = signoff.comment_cs.strip() or previous.explanation_cs
    return previous.model_copy(update={
        "assessment_id": f"{previous.case_id}-qa-v{version}-{status}", "version": version, "status": status,
        "traffic_light": "Green", "explanation_cs": explanation,
        "grade": grade, "candidate_set": (grade,),
        "events": events, "cci": cci([event.grade for event in events if event.grade]) if events else previous.cci,
        "signed_by": signoff.practitioner, "original_ai_draft_id": original_id,
        "replaces_assessment_id": previous.assessment_id,
    })


__all__ = ["AssessmentService", "ClinicianSignOff", "collapse_cascades", "revise_assessment"]
