from collections.abc import Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from jipiti.events import assemble_events
from jipiti.models import (
    Assessment,
    CaseAnalysis,
    CDGrade,
    DecisionVerdict,
    EventAssessment,
    EvidenceSpan,
    Finding,
    FindingKind,
    ModelProvenance,
    QualityAssessment,
)


@dataclass
class Document:
    doc_id: str
    typ_dokumentu: str
    day_offset: int
    content: str
    index: int = 0
    hour_offset: float = 0.0
    reason: str = ""
    note: str = ""
    retrieve_failed: bool = False
    is_duplicate: bool = False
    metadata: dict[str, str] = field(default_factory=dict)


def case(content: str = "Revize v CA.", episode_id: str = "CASE-001") -> SimpleNamespace:
    document = Document("CASE-DOC-001", "INP.Epikriza", 4, content)
    return SimpleNamespace(
        episode_id=episode_id,
        sex="žena",
        age=64,
        diagnosis_code="C250",
        admit_day=-1,
        discharge_day=7,
        op_start_hour=8.0,
        op_end_hour=12.0,
        operation_titles=["Pankreatoduodenektomie"],
        documents=[document],
    )


def findings(quote: str = "Revize v CA.", doc_id: str = "CASE-DOC-001") -> list[Finding]:
    def span() -> list[EvidenceSpan]:
        return [EvidenceSpan(doc_id=doc_id, text=quote, char_start=0, char_end=len(quote))]

    return [
        Finding(
            finding_id="F1",
            kind=FindingKind.DEVIATION,
            content="Pooperační kolekce v podbřišku.",
            why="Odchylka od očekávaného pooperačního průběhu.",
            day_offset=4,
            evidence=span(),
        ),
        Finding(
            finding_id="F2",
            kind=FindingKind.INTERVENTION,
            content="Revize v celkové anestezii.",
            why="Terapeutická eskalace v CA odpovídá stupni IIIb.",
            day_offset=4,
            evidence=span(),
            target_finding_ids=["F1"],
        ),
        Finding(
            finding_id="F3",
            kind=FindingKind.CONTEXT,
            content="Stav po pankreatoduodenektomii.",
            why="Kontext primární operace, nikoli nová komplikace.",
            day_offset=4,
            evidence=span(),
        ),
    ]


def analysis(
    *,
    grade: CDGrade | None = CDGrade.IIIB,
    candidates: Sequence[CDGrade] | None = None,
    missing: Sequence[str] = (),
    why: str = "Revize v celkové anestezii odpovídá stupni IIIb.",
    quote: str = "Revize v CA.",
    doc_id: str = "CASE-DOC-001",
) -> CaseAnalysis:
    candidate_grades = list(candidates) if candidates is not None else ([grade] if grade is not None else [])
    extracted = findings(quote=quote, doc_id=doc_id)
    events = assemble_events(extracted)
    assessed = [
        EventAssessment(
            event_id=event.event_id,
            finding_ids=event.finding_ids,
            assessment=Assessment(
                grade=grade,
                candidate_grades=candidate_grades,
                why=why,
                missing_information=list(missing),
                decision=DecisionVerdict(
                    model_id="fake-head",
                    choice=grade,
                    candidates=candidate_grades,
                    confidence=0.82,
                    probabilities={"IIIa": 0.18, "IIIb": 0.82},
                ),
            ),
        )
        for event in events
    ]
    return CaseAnalysis(findings=extracted, events=assessed)


def analysis_for(document: Document, **kwargs: Any) -> CaseAnalysis:
    content = document.content or "x"
    return analysis(quote=content[:40], doc_id=document.doc_id, **kwargs)


def multi_event_analysis(
    *,
    first_grade: CDGrade = CDGrade.IIIA,
    second_grade: CDGrade = CDGrade.I,
    quote: str = "Revize v CA.",
    doc_id: str = "CASE-DOC-001",
) -> CaseAnalysis:
    """Two independent complication events: one IIIa and one I."""

    def event_findings(prefix: str, kind: FindingKind, targets: list[str]) -> Finding:
        return Finding(
            finding_id=prefix,
            kind=kind,
            content=f"{prefix} content",
            why=f"{prefix} why",
            day_offset=4,
            evidence=[EvidenceSpan(doc_id=doc_id, text=quote, char_start=0, char_end=len(quote))],
            target_finding_ids=targets,
        )

    extracted = [
        event_findings("F1", FindingKind.DEVIATION, []),
        event_findings("F2", FindingKind.INTERVENTION, ["F1"]),
        event_findings("F3", FindingKind.DEVIATION, []),
        event_findings("F4", FindingKind.INTERVENTION, ["F3"]),
    ]
    events = assemble_events(extracted)
    return CaseAnalysis(
        findings=extracted,
        events=[
            EventAssessment(
                event_id=event.event_id,
                finding_ids=event.finding_ids,
                assessment=Assessment(
                    grade=first_grade if index == 0 else second_grade,
                    why=f"{event.event_id} why",
                ),
            )
            for index, event in enumerate(events)
        ],
    )


def draft() -> QualityAssessment:
    case_analysis = analysis()
    return QualityAssessment(
        assessment_id="CASE-001-qa-v1-preliminary",
        case_id="CASE-001",
        version=1,
        status="preliminary",
        traffic_light="Red",
        explanation_cs="Chybí kalibrační model.",
        grade=CDGrade.IIIB,
        candidate_set=(CDGrade.IIIB,),
        cci=33.7,
        findings=findings(),
        events=case_analysis.events,
        why="Revize v celkové anestezii odpovídá stupni IIIb.",
        provenance=ModelProvenance(
            model_id="fake-model",
            decision_model_id="fake-head",
            structured_output="native",
            prompt_fingerprint="test-prompt-0001",
            endpoint="https://fhir.test",
            provider="fake",
        ),
    )


class FakeDecisionModel:
    descriptor = ModelProvenance(
        model_id="fake-model",
        structured_output="native",
        prompt_fingerprint="test-prompt-0001",
        endpoint="https://fhir.test",
        provider="fake",
    )

    def __init__(self, result: CaseAnalysis | None = None):
        self.result = result

    def analyze(self, documents: Sequence[Any]) -> CaseAnalysis:
        if self.result is not None:
            return self.result
        document = documents[0]
        return analysis_for(document)
