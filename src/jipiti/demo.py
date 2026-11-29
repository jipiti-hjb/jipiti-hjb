"""Credential-free demo mode.

The fixture model is not a grader. It recognizes only the bundled synthetic SYN-DEMO case and
returns a fixed analysis so the real service, FHIR mapping, review UI, and sign-off can run
without a provider key. Any other document is rejected.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from .decision import DecisionModelError
from .events import assemble_events
from .extraction import align_span
from .ingestion import parse_case_xml
from .models import (
    Assessment,
    CaseAnalysis,
    CDGrade,
    ClinicalDocument,
    EventAssessment,
    EvidenceSpan,
    Finding,
    FindingKind,
    ModelProvenance,
)
from .service import AssessmentService
from .store import AssessmentRepository

DEMO_CASE_ID = "SYN-DEMO"
DEMO_XML = "data/cases/SYN-DEMO.xml"

_DEVIATION_QUOTE = "Pro kolekci v prostoru anastomózy indikována revize."
_INTERVENTION_QUOTE = "Provedena relaparotomie v celkové anestézii s drenáží."
_CONTEXT_QUOTE = "Pankreatoduodenektomie"


def _span(documents: Sequence[ClinicalDocument], quote: str) -> EvidenceSpan:
    for document in documents:
        content = document.content or ""
        if quote in content:
            return align_span(document.doc_id, content, quote)
    raise DecisionModelError("Demo fixture only supports the bundled SYN-DEMO case.")


class DemoDecisionModel:
    """A fixed, non-clinical analysis for the bundled synthetic demo case."""

    name = "demo-fixture"

    @property
    def descriptor(self) -> ModelProvenance:
        return ModelProvenance(
            model_id="demo-fixture",
            prompt_fingerprint="demo-fixture",
            structured_output="fixture",
            provider="fixture",
        )

    def analyze(self, documents: Sequence[ClinicalDocument]) -> CaseAnalysis:
        if not any(str(document.doc_id).startswith(DEMO_CASE_ID) for document in documents):
            raise DecisionModelError("Demo fixture only supports the bundled SYN-DEMO case.")
        findings = [
            Finding(
                finding_id="F1",
                kind=FindingKind.DEVIATION,
                content="Pooperační kolekce v prostoru anastomózy.",
                why="Odchylka od očekávaného pooperačního průběhu.",
                day_offset=5,
                evidence=[_span(documents, _DEVIATION_QUOTE)],
            ),
            Finding(
                finding_id="F2",
                kind=FindingKind.INTERVENTION,
                content="Relaparotomie v celkové anestézii s drenáží.",
                why="Terapeutická eskalace v celkové anestézii odpovídá stupni IIIb.",
                day_offset=5,
                evidence=[_span(documents, _INTERVENTION_QUOTE)],
                target_finding_ids=["F1"],
            ),
            Finding(
                finding_id="F3",
                kind=FindingKind.CONTEXT,
                content="Stav po pankreatoduodenektomii.",
                why="Kontext primární operace, nikoli nová komplikace.",
                day_offset=0,
                evidence=[_span(documents, _CONTEXT_QUOTE)],
            ),
        ]
        events = assemble_events(findings)
        if len(events) != 1:
            raise DecisionModelError("Demo fixture expected exactly one complication event.")
        event = events[0]
        return CaseAnalysis(
            findings=findings,
            events=[
                EventAssessment(
                    event_id=event.event_id,
                    finding_ids=event.finding_ids,
                    assessment=Assessment(
                        grade=CDGrade.IIIB,
                        candidate_grades=[CDGrade.IIIB],
                        why="Revize v celkové anestézii odpovídá stupni IIIb.",
                    ),
                )
            ],
        )


def seed_demo(
    repository: AssessmentRepository,
    service: AssessmentService,
    *,
    xml_path: str | Path | None = None,
) -> bool:
    """Seed the in-memory demo once. Returns False when data already exists."""
    if repository.list_assessments():
        return False
    path = Path(xml_path or os.getenv("JIPITI_DEMO_XML", DEMO_XML))
    if not path.is_file():
        raise RuntimeError(f"Demo XML not found: {path}")
    parsed = parse_case_xml(path, case_id=DEMO_CASE_ID)
    assessment = service.assess(parsed)
    repository.create_assessment(parsed, assessment)
    return True


__all__ = ["DEMO_CASE_ID", "DEMO_XML", "DemoDecisionModel", "seed_demo"]
