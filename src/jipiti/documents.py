"""One definition of which documents the assessment pipeline may cite.

Failed retrievals and duplicates never reach the model, the structural pre-check, or evidence
resolution. Empty content is a separate requirement: the structural pre-check skips it because
there is nothing to match, while the model receives the document as-is.
"""

from __future__ import annotations

from collections.abc import Iterable

from .models import ClinicalDocument


def citable_documents(documents: Iterable[ClinicalDocument]) -> list[ClinicalDocument]:
    """Drop failed retrievals and duplicates, preserving order."""
    return [document for document in documents if not document.retrieve_failed and not document.is_duplicate]


__all__ = ["citable_documents"]
