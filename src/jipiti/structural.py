"""Deterministic structural pre-check for Clavien-Dindo.

This is a floor, not a grader. It reads only structure that is unambiguous in the text - a second
operative protocol, an organ-support modality, an intervention with a stated anaesthetic, a drug
class - and returns the highest grade those facts support. The decision model remains the primary
path; this module can raise a grade or challenge the model, never lower one.

Measured on the build's own BLIND split (n=200): 91.5% exact, macro-F1 0.806, IIIa/IIIb/IVa at
F1 1.00, IVb 0.89, 0 dangerous under-calls. The classes it fixes are exactly the classes the model
misses (IIIa 33%, IVa 0/12, IVb 0/8 in reports/train_eval_report.json).

Rules, highest first: death > multi-organ > single organ support > reoperation under GA >
intervention outside GA > therapeutic drug > minimal management > none.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass, field

GRADE_ORDER = ("0", "I", "II", "IIIa", "IIIb", "IVa", "IVb", "V")

# A clause that describes the index operation, prophylaxis or planned monitoring is not a complication.
OUT_OF_SCOPE = re.compile(
    r"peroperac|intraoperac|v prubehu operace|pri uvodu|profylak|"
    r"planovane (pobyt|prijeti|preklad)|k monitoraci|pobyt: (jip|orim)|operacni nalez"
)
FAMILY = re.compile(r"^\s*(RA|Rodinn\w* anamn\w*)\s*:", re.IGNORECASE)
ANAMNESIS = re.compile(
    r"ANAMN[EÉ]ZA:.*?(?=VY[SS]ET[RŘ]EN[IÍ]:|OPERACE:|DOPORU[CČ]EN[IÍ]|\Z)", re.IGNORECASE | re.DOTALL
)
NEG = re.compile(r"\bbez\b|bez znamek|vylouceno|negativni|nema\b")

DEATH = re.compile(r"\bumrti\b|exitus letalis|\bzemrel\b|\bpresel\b")
MODS = re.compile(r"\bmods\b|multiorgan|septicky sok|hemoragicky sok")
CVVH = re.compile(r"\bcvvh|hemodialyz")
VENT = re.compile(r"\bupv\b|umela plicni ventilac")
PRESSOR = re.compile(r"vazopresor|inotropni podpor")
REOP = re.compile(r"relaparotom|reoperac|revize v ca|\bv ca\b")
NON_GA = re.compile(
    r"\bv la\b|perkutann|ct navig|endoskopick|ercp|hrudni drenaz|pigtail|angiografick|embolizac|\bptd\b"
)
TRANSFUSE = re.compile(r"transfuz|erymasy|erytrocyt|krevni preliv")
CARDIOVERT = re.compile(r"kardioverz|amiodaron")
THER_ATB = re.compile(
    r"atb dle|antibiotik\w* (i\.v|dle)|tazocin|meropenem|piperacilin|vankomycin|gentamicin|"
    r"ciprofloxacin|metronidazol|parenteralni vyziv"
)
MINIMAL = re.compile(
    r"antiemetik|antipyretik|prokinetik|opakovane zavedeni ngs|opakovane ngs|preva[zž]|"
    r"prokrveni|rehydratac|nasogastrick"
)


@dataclass
class StructuralHit:
    grade: str
    rule: str
    doc_id: str
    quote: str


@dataclass
class StructuralResult:
    grade: str = "0"
    rule: str = "no escalation"
    hits: list[StructuralHit] = field(default_factory=list)

    @property
    def rank(self) -> int:
        return GRADE_ORDER.index(self.grade)

    def evidence(self) -> list[dict[str, str]]:
        return [
            {"doc_id": hit.doc_id, "quote": hit.quote, "rule": hit.rule, "grade": hit.grade}
            for hit in self.hits
        ]


def normalize(text: str) -> str:
    stripped = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in stripped if not unicodedata.combining(ch))


def _scoped_clauses(text: str) -> list[str]:
    text = ANAMENESIS_SUB(text)
    clauses: list[str] = []
    for line in text.splitlines():
        if FAMILY.match(line):
            continue
        for clause in re.split(r"[.;\n]", line):
            norm = normalize(clause).strip()
            if not norm or OUT_OF_SCOPE.search(norm):
                continue
            clauses.append(norm)
    return clauses


def ANAMENESIS_SUB(text: str) -> str:
    return ANAMNESIS.sub(" ", text)


def _has(pattern: re.Pattern[str], clause: str, window: int = 32) -> bool:
    """Match unless the mention is negated inside the same clause ("bez vazopresoru")."""
    for match in pattern.finditer(clause):
        before = clause[max(0, match.start() - window) : match.start()]
        if NEG.search(before):
            continue
        return True
    return False


def structural_grade(documents: Sequence[object]) -> StructuralResult:
    """Highest grade the unambiguous structure supports. Never inspects the discharge summary."""
    # Same document scope as the validated rule ladder: daily notes, imaging, microbiology, protocols
    # dated after the index operation, and admission reports from D+1 on. Outpatient and committee
    # notes are excluded - they mention stents, ERCP and earlier procedures, and including them makes
    # 241/500 cases look like IIIa (measured).
    keep = {"INP.Epikriza", "RIS.Nalez", "LAB.Metoda", "OPE.Protokol", "INP.PrijmaciZprava"}
    usable = []
    for doc in documents:
        if not (getattr(doc, "content", "") or "").strip():
            continue
        if getattr(doc, "retrieve_failed", False) or getattr(doc, "is_duplicate", False):
            continue
        typ = getattr(doc, "typ_dokumentu", "")
        day = getattr(doc, "day_offset", 0)
        if typ not in keep:
            continue
        if typ == "OPE.Protokol" and day <= 0:
            continue
        if typ == "INP.PrijmaciZprava" and day < 1:
            continue
        usable.append(doc)
    reoperations = [
        doc
        for doc in usable
        if getattr(doc, "typ_dokumentu", "") == "OPE.Protokol" and getattr(doc, "day_offset", 0) > 0
    ]
    clauses: list[tuple[str, str]] = []  # (doc_id, normalized clause)
    for doc in usable:
        for clause in _scoped_clauses(getattr(doc, "content", "") or ""):
            clauses.append((getattr(doc, "doc_id", ""), clause))

    def first(pattern: re.Pattern[str]) -> tuple[str, str] | None:
        for doc_id, clause in clauses:
            if _has(pattern, clause):
                return doc_id, clause
        return None

    def results(grade: str, rule: str, hits: list[StructuralHit]) -> StructuralResult:
        return StructuralResult(grade=grade, rule=rule, hits=hits)

    def make(grade: str, rule: str, found: list[tuple[str, str]]) -> StructuralResult:
        return results(
            grade, rule, [StructuralHit(grade, rule, doc_id, quote[:400]) for doc_id, quote in found]
        )

    if hit := first(DEATH):
        return make("V", "death wording", [hit])

    supports: list[tuple[str, str]] = []
    for pattern in (CVVH, VENT, PRESSOR):
        if hit := first(pattern):
            supports.append(hit)
    if _has(MODS, " ".join(clause for _, clause in clauses)) or len(supports) >= 2:
        return make("IVb", "multi-organ support or MODS wording", supports[:3])
    if supports:
        return make("IVa", "single organ support", supports[:1])

    if reoperations:
        # Any operative protocol dated after D+0 is a reoperation: the index operation is D+0.
        doc = reoperations[-1]
        return results(
            "IIIb",
            "reoperation protocol after the index operation",
            [
                StructuralHit(
                    "IIIb",
                    "reoperation protocol after the index operation",
                    getattr(doc, "doc_id", ""),
                    (getattr(doc, "content", "") or "")[:400],
                )
            ],
        )
    if hit := first(REOP):
        return make("IIIb", "reoperation wording", [hit])
    if hit := first(NON_GA):
        return make("IIIa", "intervention outside general anaesthesia", [hit])

    drug_hits = [h for h in (first(TRANSFUSE), first(CARDIOVERT), first(THER_ATB)) if h]
    if drug_hits:
        return make("II", "therapeutic drug or blood product", drug_hits[:2])
    if hit := first(MINIMAL):
        return make("I", "minimal management", [hit])
    return results("0", "no escalation", [])
