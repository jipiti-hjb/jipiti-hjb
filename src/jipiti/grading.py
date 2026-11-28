"""Specialty-independent Clavien-Dindo and CCI rules; no statistical shrinkage."""

from __future__ import annotations
from itertools import product
import math

from .models import CDGrade, GRADE_RANK, CandidateEvent, ComplicationEvent, Intervention

CCI_WEIGHTS = {
    CDGrade.I: 300,
    CDGrade.II: 1750,
    CDGrade.IIIA: 2750,
    CDGrade.IIIB: 4550,
    CDGrade.IVA: 7200,
    CDGrade.IVB: 8550,
}


def intervention_grades(intervention: Intervention) -> tuple[tuple[CDGrade, ...], str]:
    if intervention.category == "death":
        return (CDGrade.V,), "Dokumentováno úmrtí."
    if intervention.category == "organ_support":
        grade = CDGrade.IVB if intervention.organ_systems > 1 else CDGrade.IVA
        return (grade,), "Podpora jednoho či více orgánových systémů."
    if intervention.category == "procedure":
        if intervention.anesthesia == "CA":
            return (CDGrade.IIIB,), "Intervence v celkové anestézii (CA)."
        if intervention.anesthesia in ("LA", "INTRINSIC"):
            return (CDGrade.IIIA,), "Intervence bez nutnosti CA (LA či intrinsicky ne-GA výkon)."
        return (CDGrade.IIIA, CDGrade.IIIB), "Chybí dokumentace anestézie; nelze rozlišit IIIa a IIIb."
    if intervention.category == "medication":
        return (CDGrade.II,), "Cílená farmakologická intervence pro odchylku."
    return (CDGrade.I,), "Dokumentovaná odchylka bez eskalace vyžadující vyšší stupeň."


def grade_event(event: CandidateEvent) -> ComplicationEvent:
    candidates: set[CDGrade] = set()
    explanations: list[str] = []
    for intervention in event.interventions or ([Intervention(description=event.deviation.description, category="none")]):
        grades, explanation = intervention_grades(intervention)
        if not candidates:
            candidates = set(grades)
        else:
            candidates = {max((left, right), key=lambda grade: GRADE_RANK[grade]) for left, right in product(candidates, grades)}
        explanations.append(explanation)
    ordered = tuple(sorted(candidates, key=GRADE_RANK.__getitem__))
    return ComplicationEvent(
        **event.model_dump(),
        grade=ordered[-1] if ordered else None,
        candidate_set=ordered,
        rule_reason=" ".join(explanations),
    )


def aggregate_grades(events: list[ComplicationEvent]) -> tuple[CDGrade, ...]:
    event_sets = [event.candidate_set for event in events if event.candidate_set]
    if not event_sets:
        return (CDGrade.NONE,)
    return tuple(sorted({max(combination, key=lambda grade: GRADE_RANK[grade]) for combination in product(*event_sets)}, key=GRADE_RANK.__getitem__))


def cci(grades: list[CDGrade | str]) -> float:
    normalized = [CDGrade(grade) for grade in grades]
    if CDGrade.V in normalized:
        return 100.0
    total = sum(CCI_WEIGHTS.get(grade, 0) for grade in normalized)
    return round(min(100.0, math.sqrt(total) / 2.0), 1) if total else 0.0


__all__ = ["CCI_WEIGHTS", "intervention_grades", "grade_event", "aggregate_grades", "cci"]
