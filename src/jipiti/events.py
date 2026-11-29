"""Deterministic grouping of findings into complication events."""

from __future__ import annotations

from .models import EVENT_FINDING_KINDS, Assessment, CDGrade, EventAssessment, Finding


def assemble_events(findings: list[Finding]) -> list[EventAssessment]:
    """Group findings into complication events without a model call.

    An event is a connected component of deviation and intervention findings linked through
    `target_finding_ids` (ADR-0002 cascade collapse: fistula -> abscess -> septic shock is one
    event because the chain links them). Context findings never create an event; the event's
    assessment is filled by the decision model, not this function.
    """
    event_findings = [f for f in findings if f.kind in EVENT_FINDING_KINDS]
    parent: dict[str, str] = {f.finding_id: f.finding_id for f in event_findings}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for finding in event_findings:
        for target in finding.target_finding_ids:
            if target in parent:
                union(finding.finding_id, target)

    components: dict[str, list[str]] = {}
    for finding in event_findings:
        components.setdefault(find(finding.finding_id), []).append(finding.finding_id)

    events: list[EventAssessment] = []
    for index, (_, ids) in enumerate(sorted(components.items()), start=1):
        events.append(
            EventAssessment(
                event_id=f"E{index}",
                finding_ids=sorted(ids),
                assessment=Assessment(
                    grade=None,
                    candidate_grades=[CDGrade.NONE],
                    why=f"Automaticky sestavená událost {index}. Čeká na klasifikaci.",
                    missing_information=["Rozhodovací model nebyl spuštěn."],
                ),
            )
        )
    return events


__all__ = ["assemble_events"]
