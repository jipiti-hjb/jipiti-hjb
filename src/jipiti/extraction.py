"""Layer 0/1 reference extraction.

The deterministic extractor is deliberately transparent and fully local. A DSPy/Pydantic-AI
provider can replace `_extract_pass` through the same typed boundary without changing grading,
triage, or persistence. This module makes no LLM calls and no diagnostic-performance claims.
"""

from __future__ import annotations
from dataclasses import dataclass
import hashlib
import re
import unicodedata
from typing import Any, Iterable

from .models import CandidateEvent, Deviation, EvidenceSpan, Intervention

WHITESPACE_RE = re.compile(r"(?<=[.!?])\s+|\n+")


def fold(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)).lower()


def quarantine(text: str) -> str:
    """Exclude family history and operative index findings from postoperative evidence."""
    return re.sub(
        r"rodinn[áa]\s+anamn[ée]za\s*:.*?(?=(?:pracovn[íi]\s+diag|osobn[íi]\s+anamn|klinick[ée]\s+vyš|$))",
        " ",
        text or "",
        flags=re.IGNORECASE | re.DOTALL,
    )


def align_span(doc_id: str, content: str, quote: str) -> EvidenceSpan:
    """Resolve original offsets after extraction; malformed spans are kept ungrounded."""
    if not quote.strip():
        return EvidenceSpan(doc_id=doc_id, text=quote or "(prázdná citace)")
    exact = content.find(quote)
    if exact >= 0:
        return EvidenceSpan(doc_id=doc_id, text=content[exact:exact + len(quote)], char_start=exact, char_end=exact + len(quote))

    normalized_chars: list[str] = []
    offsets: list[int] = []
    for position, char in enumerate(content):
        if char.isspace():
            normalized = " "
        else:
            normalized = fold(char)
        for normalized_char in normalized:
            if normalized_char == " " and (not normalized_chars or normalized_chars[-1] == " "):
                continue
            normalized_chars.append(normalized_char)
            offsets.append(position)
    while normalized_chars and normalized_chars[-1] == " ":
        normalized_chars.pop()
        offsets.pop()
    normalized = "".join(normalized_chars)
    needle = re.sub(r"\s+", " ", fold(quote)).strip()
    match = normalized.find(needle)
    if match < 0 or not offsets:
        return EvidenceSpan(doc_id=doc_id, text=quote.strip())
    start, end = offsets[match], offsets[match + len(needle) - 1] + 1
    return EvidenceSpan(doc_id=doc_id, text=content[start:end], char_start=start, char_end=end)


def _event(doc: Any, day_offset: int, kind: str, sentence: str, intervention: Intervention, group: str | None = None) -> CandidateEvent:
    event_id = "EV-" + hashlib.sha256(f"{doc.doc_id}|{kind}|{sentence}".encode()).hexdigest()[:20]
    return CandidateEvent(
        event_id=event_id,
        day_offset=day_offset,
        deviation=Deviation(description=sentence.strip()),
        interventions=[intervention],
        evidence=[align_span(doc.doc_id, doc.content, sentence)],
        causal_group=group or kind,
    )


def _has_prophylaxis_context(text: str) -> bool:
    return bool(re.search(r"profylax|prevenc[ei]", text))


def _is_postoperative_history(text: str) -> bool:
    """Follow-up wording is not a fresh operation, even when repeated in later daily notes."""
    return bool(re.match(
        r"^\s*(?:(?:obj|subj|stav)\.?\s*:?\s*)?(?:po|s\.?\s*p\.?|st\.?\s*p\.?)\s+(?:relaparotom|reviz|operac)",
        text,
    ))


def _extract_pass(documents: Iterable[Any], *, masked: bool) -> list[CandidateEvent]:
    events: list[CandidateEvent] = []
    for doc in sorted(documents, key=lambda d: (d.day_offset, d.hour_offset, d.index)):
        text = (doc.content or "").strip()
        if not text or doc.retrieve_failed or doc.is_duplicate:
            continue
        if masked and doc.typ_dokumentu == "INP.ZaverecnaZprava":
            text = "\n".join(s for s in WHITESPACE_RE.split(text) if re.search(r"exitus|zemrel|zemrela", fold(s)))
        elif doc.typ_dokumentu == "PAC.Anamneza":
            continue
        text = quarantine(text)
        for sentence in WHITESPACE_RE.split(text):
            sentence = sentence.strip()
            bent = fold(sentence)
            if not sentence or "bez komplikac" in bent or not bent:
                continue
            if re.search(r"exitus letalis|nemocn[aáy]\s+zemrel|pacient\s+zemrel", bent):
                events.append(_event(doc, doc.day_offset, "death", sentence, Intervention(description=sentence, category="death"), "mortality"))
                continue
            # Index-operation anesthesia and prophylaxis are not postoperative complications.
            if doc.typ_dokumentu == "OPE.Protokol" and doc.day_offset <= 0:
                continue
            if re.search(r"multiorgan\w*\s+selh|septic\w*\s+sok.*selh", bent):
                events.append(_event(doc, doc.day_offset, "organ_support", sentence, Intervention(description=sentence, category="organ_support", organ_systems=2), "organ_failure"))
            elif re.search(r"hemodialyz|mechanick\w*\s+ventilac|kardiopulmonalni\s+resuscit", bent):
                events.append(_event(doc, doc.day_offset, "organ_support", sentence, Intervention(description=sentence, category="organ_support", organ_systems=1), "organ_failure"))
            elif re.search(r"relaparotom|reviz[ei]|laparotom", bent) and doc.day_offset >= 0 and not _is_postoperative_history(bent):
                modality = "CA" if re.search(r"celkov\w*\s+anestez|\bv\s+ca\b", bent) else "LA" if re.search(r"lokalni\s+anestez|\bv\s+la\b", bent) else "UNKNOWN"
                group = "infection" if re.search(r"fistul|absces|kolekc", bent) else "reintervention"
                events.append(_event(doc, doc.day_offset, "procedure", sentence, Intervention(description=sentence, category="procedure", anesthesia=modality), group))
            elif re.search(r"endoskop|emboliz|\bptd\b|ct\s*drenaz", bent):
                modality = "CA" if re.search(r"celkov\w*\s+anestez|\bv\s+ca\b", bent) else "INTRINSIC"
                events.append(_event(doc, doc.day_offset, "procedure", sentence, Intervention(description=sentence, category="procedure", anesthesia=modality), "infection" if "drenaz" in bent else "intervention"))
            elif re.search(r"\bdrenaz\b|\bpunkc", bent):
                modality = "CA" if re.search(r"celkov\w*\s+anestez|\bv\s+ca\b", bent) else "LA" if re.search(r"lokalni\s+anestez|\bv\s+la\b", bent) else "UNKNOWN"
                events.append(_event(doc, doc.day_offset, "procedure", sentence, Intervention(description=sentence, category="procedure", anesthesia=modality), "infection"))
            elif (re.search(r"\batb\b|antibioti", bent) or "transfuz" in bent) and not _has_prophylaxis_context(bent) and not re.search(r"bez\s+atb|bez\s+antibioti|bez\s+transfuz", bent):
                events.append(_event(doc, doc.day_offset, "medication", sentence, Intervention(description=sentence, category="medication"), "infection" if re.search(r"infekc|fistul|seps", bent) else "medication"))
            elif re.search(r"biochemick\w*\s+(leak|pankreati\w*\s+fistul)|subfebril", bent):
                events.append(_event(doc, doc.day_offset, "deviation", sentence, Intervention(description=sentence, category="none"), "infection" if "fistul" in bent or "leak" in bent else "deviation"))
    return events


@dataclass(frozen=True)
class DualPassExtraction:
    full_events: list[CandidateEvent]
    masked_events: list[CandidateEvent]
    passes_agree: bool
    explanation_cs: str


def extract_dual_perspectives(documents: Iterable[Any]) -> DualPassExtraction:
    docs = list(documents)
    full = _extract_pass(docs, masked=False)
    masked = _extract_pass(docs, masked=True)
    signature = lambda events: {(e.causal_group, e.day_offset, e.event_id) for e in events}
    agree = signature(full) == signature(masked)
    explanation = "Obě nezávislé perspektivy poskytly shodný soubor událostí." if agree else "Perspektivy se liší; nutné klinické posouzení, zejména u důkazů dostupných pouze v propouštěcí zprávě."
    return DualPassExtraction(full, masked, agree, explanation)


__all__ = ["DualPassExtraction", "align_span", "extract_dual_perspectives", "fold", "quarantine"]
