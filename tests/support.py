from collections.abc import Sequence
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from jipiti.models import (
    Assessment,
    CDGrade,
    DocumentAnalysis,
    EvidenceSpan,
    Finding,
    FindingKind,
    FindingTriage,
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
            triage=FindingTriage.GREEN,
            evidence=span(),
        ),
        Finding(
            finding_id="F2",
            kind=FindingKind.INTERVENTION,
            content="Revize v celkové anestezii.",
            why="Terapeutická eskalace v CA odpovídá stupni IIIb.",
            day_offset=4,
            triage=FindingTriage.GREEN,
            evidence=span(),
            target_finding_ids=["F1"],
        ),
        Finding(
            finding_id="F3",
            kind=FindingKind.CONTEXT,
            content="Stav po pankreatoduodenektomii.",
            why="Kontext primární operace, nikoli nová komplikace.",
            day_offset=4,
            triage=FindingTriage.GREEN,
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
) -> DocumentAnalysis:
    candidate_grades = list(candidates) if candidates is not None else ([grade] if grade is not None else [])
    return DocumentAnalysis(
        findings=findings(quote=quote, doc_id=doc_id),
        assessment=Assessment(
            grade=grade,
            candidate_grades=candidate_grades,
            why=why,
            missing_information=list(missing),
        ),
    )


def analysis_for(
    document: Document,
    *,
    grade: CDGrade | None = CDGrade.IIIB,
    candidates: Sequence[CDGrade] | None = None,
    missing: Sequence[str] = (),
    why: str = "Rozhodovací model.",
) -> DocumentAnalysis:
    quote = (document.content or "x")[: min(40, len(document.content or "x"))]
    return analysis(
        grade=grade,
        candidates=candidates,
        missing=missing,
        why=why,
        quote=quote,
        doc_id=document.doc_id,
    )


def draft() -> QualityAssessment:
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
        why="Revize v celkové anestezii odpovídá stupni IIIb.",
    )


class FakeDecisionModel:
    name = "fake"

    def __init__(self, result: DocumentAnalysis | None = None):
        self.result = result

    def analyze(self, documents: Sequence[Any]) -> DocumentAnalysis:
        if self.result is not None:
            return self.result
        document = documents[0]
        return analysis_for(document)
