"""Application-level vector indexing/search over a rebuildable derived IRIS cache."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import Any, Protocol

from .models import QualityAssessment

MAX_EMBED_CHARS = 6000


class Embedder(Protocol):
    def embed_passage(self, text: str) -> list[float]: ...


class VectorStorePort(Protocol):
    def upsert(self, case_id: str, vector: Sequence[float], grade: str, cci: float, digest: str) -> None: ...
    def nearest(self, case_id: str, k: int = 5) -> list[Any]: ...
    def update_metadata(self, case_id: str, grade: str, cci: float) -> None: ...
    def count(self) -> int: ...


def _value(item: Any, name: str, default: Any = None) -> Any:
    return item.get(name, default) if isinstance(item, dict) else getattr(item, name, default)


def clinical_passage(case: Any, max_chars: int = MAX_EMBED_CHARS) -> str:
    """Build a source-text passage without altering canonical FHIR documents."""
    documents = sorted(
        (doc for doc in case.documents if (doc.content or "").strip()),
        key=lambda doc: (doc.day_offset, doc.hour_offset, getattr(doc, "index", 0)),
    )
    text = "\n".join(f"{doc.typ_dokumentu} D{doc.day_offset:+d}: {doc.content}" for doc in documents)
    return text[:max_chars]


class CaseVectorService:
    """Indexes one assessment's source text and searches the derived IRIS HNSW cache."""

    def __init__(self, *, embedder: Embedder, store: VectorStorePort):
        self.embedder = embedder
        self.store = store

    def index_case(self, case: Any, assessment: QualityAssessment) -> None:
        text = clinical_passage(case)
        if not text.strip():
            raise ValueError("Case has no indexable clinical text.")
        vector = self.embedder.embed_passage(text)
        if len(vector) != 384:
            raise ValueError(f"Expected 384-dim embedding, got {len(vector)}")
        if assessment.grade is None or assessment.cci is None:
            return
        # The cache is derived and must not become a second copy of source documents.
        digest = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()
        self.store.upsert(case.episode_id, vector, assessment.grade.value, assessment.cci, digest)

    def update_metadata(self, case_id: str, grade: str, cci: float) -> None:
        self.store.update_metadata(case_id, grade, cci)

    def similar(self, case_id: str, k: int = 5) -> list[dict[str, Any]]:
        if not 1 <= k <= 50:
            raise ValueError("k must be between 1 and 50.")
        return [
            {
                "case_id": _value(match, "case_id", _value(match, "item_id")),
                "similarity": float(_value(match, "similarity", _value(match, "score", 0.0))),
                "grade": _value(match, "grade"),
                "cci": _value(match, "cci"),
                "digest": _value(match, "digest"),
            }
            for match in self.store.nearest(case_id, k)
        ]

    def count(self) -> int:
        return int(self.store.count())


__all__ = ["CaseVectorService", "Embedder", "VectorStorePort", "clinical_passage"]
