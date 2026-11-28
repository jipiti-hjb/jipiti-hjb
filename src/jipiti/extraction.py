"""Evidence resolution for decision-model output.

The decision model emits a document id and a verbatim quote. This module resolves the quote
back to the original document offsets. A quote that cannot be resolved is an extraction error;
the agent adapter turns it into a `ModelRetry` and keeps it flagged as ungrounded after the
retry cap, so the pipeline never silently drops a finding.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

from .models import DocumentAnalysis, EvidenceSpan


class EvidenceError(ValueError):
    """One or more quotes do not occur in the cited source documents."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("\n".join(errors))


def fold(text: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c)
    ).lower()


def align_span(doc_id: str, content: str, quote: str) -> EvidenceSpan:
    """Resolve original offsets after extraction; malformed spans are kept ungrounded."""
    if not quote.strip():
        return EvidenceSpan(doc_id=doc_id, text=quote or "(prázdná citace)")
    exact = content.find(quote)
    if exact >= 0:
        return EvidenceSpan(
            doc_id=doc_id,
            text=content[exact : exact + len(quote)],
            char_start=exact,
            char_end=exact + len(quote),
        )

    normalized_chars: list[str] = []
    offsets: list[int] = []
    for position, char in enumerate(content):
        normalized = " " if char.isspace() else fold(char)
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
    if not needle:
        return EvidenceSpan(doc_id=doc_id, text=quote.strip())
    match = normalized.find(needle)
    if match < 0 or not offsets:
        return EvidenceSpan(doc_id=doc_id, text=quote.strip())
    start, end = offsets[match], offsets[match + len(needle) - 1] + 1
    return EvidenceSpan(doc_id=doc_id, text=content[start:end], char_start=start, char_end=end)


def resolve_analysis(documents: Iterable[Any], analysis: DocumentAnalysis) -> DocumentAnalysis:
    """Fill exact offsets and reject citations that do not occur in the source text.

    The finding chain itself is validated by `DocumentAnalysis`; this function only handles
    grounding and day-offset inference.
    """
    by_id = {
        document.doc_id: document
        for document in documents
        if not getattr(document, "retrieve_failed", False) and not getattr(document, "is_duplicate", False)
    }
    errors: list[str] = []
    for finding in analysis.findings:
        for span in finding.evidence:
            document = by_id.get(span.doc_id)
            if document is None:
                # Never keep model-supplied offsets for an id we cannot resolve.
                span.char_start = None
                span.char_end = None
                errors.append(f"{finding.finding_id}: unknown document id {span.doc_id!r}")
                continue
            resolved = align_span(span.doc_id, document.content or "", span.text)
            if not resolved.grounded:
                # Never keep stale offsets from a previous attempt or a model-supplied span.
                span.text = resolved.text
                span.char_start = None
                span.char_end = None
                errors.append(
                    f"{finding.finding_id}: quote not found in {span.doc_id!r}: {span.text[:120]!r}"
                )
                continue
            span.text = resolved.text
            span.char_start = resolved.char_start
            span.char_end = resolved.char_end
        if finding.evidence:
            document = by_id.get(finding.evidence[0].doc_id)
            if document is not None:
                finding.day_offset = document.day_offset
    if errors:
        raise EvidenceError(errors)
    return analysis


__all__ = ["EvidenceError", "align_span", "fold", "resolve_analysis"]
