"""Reusable indexing logic and FHIR document source for IRIS vector search."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol, Sequence, runtime_checkable
from urllib.parse import urlsplit


@dataclass
class IndexSummary:

    indexed: int = 0
    failed: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


@runtime_checkable
class Embedder(Protocol):
    def embed_passage(self, text: str) -> Sequence[float]:
        ...


@runtime_checkable
class VectorSink(Protocol):
    def upsert(
        self,
        case_id: str,
        vector: Sequence[float],
        grade: str | None,
        cci: float | None,
        digest: str,
    ) -> Any:
        ...


def compute_digest(text: str) -> str:
    """Safe, short digest of clinical passage metadata (no PHI raw text)."""
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _is_same_origin(base_url: str, target_url: str) -> bool:
    target = urlsplit(target_url)
    if not target.netloc and not target.scheme:
        return True
    base = urlsplit(base_url)
    return (base.scheme, base.hostname, base.port) == (target.scheme, target.hostname, target.port)


class FhirDocumentSource:
    """Extracts, decodes, and aggregates canonical FHIR DocumentReference texts by case."""

    def __init__(
        self,
        client: Any,
        *,
        base_path: str = "/DocumentReference",
        page_size: int = 500,
        max_pages: int = 20,
        max_chars: int = 6000,
    ) -> None:
        self.client = client
        self.base_path = base_path
        self.page_size = page_size
        self.max_pages = max_pages
        self.max_chars = max_chars

    def texts_by_case(self) -> dict[str, str]:
        import base64

        cases_docs: dict[str, list[dict[str, Any]]] = {}
        client_base_url = str(getattr(self.client, "base_url", "") or "")
        current_url: str | None = self.base_path
        params: dict[str, str] | None = {"_count": str(self.page_size)}
        page_count = 0

        while current_url is not None:
            if client_base_url and not _is_same_origin(client_base_url, current_url):
                raise ValueError(f"Refusing to follow cross-origin pagination link: {current_url}")

            response = self.client.get(
                current_url,
                params=params,
                headers={"Accept": "application/fhir+json, application/json"},
            )
            response.raise_for_status()
            data = response.json()
            if not isinstance(data, dict) or data.get("resourceType") != "Bundle":
                raise ValueError(f"Malformed FHIR response: expected Bundle, got {data}")

            entries = data.get("entry")
            if entries is not None and not isinstance(entries, list):
                raise ValueError("Malformed FHIR Bundle: 'entry' must be a list")

            for entry in entries or []:
                if not isinstance(entry, dict):
                    continue
                res = entry.get("resource")
                if not isinstance(res, dict) or res.get("resourceType") != "DocumentReference":
                    continue
                subject_ref = res.get("subject", {}).get("reference", "")
                if not subject_ref:
                    continue
                case_id = subject_ref.split("/")[-1].strip()
                if not case_id:
                    continue
                cases_docs.setdefault(case_id, []).append(res)

            page_count += 1
            next_link = next(
                (item.get("url") for item in data.get("link", []) if item.get("relation") == "next"),
                None,
            )

            if next_link:
                if page_count >= self.max_pages:
                    raise RuntimeError(f"Exceeded maximum pagination depth of {self.max_pages} pages")
                current_url = next_link
                params = None  # URL already has query parameters
            else:
                current_url = None

        result: dict[str, str] = {}
        for case_id, docs in cases_docs.items():
            # Sort by date
            docs.sort(key=lambda d: str(d.get("date") or ""))
            parts: list[str] = []
            for doc in docs:
                doc_type = doc.get("type", {}).get("text") or "Document"
                doc_date = doc.get("date") or ""
                doc_texts: list[str] = []
                for content_item in doc.get("content", []):
                    attachment = content_item.get("attachment", {})
                    data_b64 = attachment.get("data")
                    if data_b64:
                        try:
                            text = base64.b64decode(data_b64).decode("utf-8", errors="replace")
                        except Exception as exc:
                            raise ValueError(
                                f"Malformed base64 attachment in DocumentReference {doc.get('id')}: {exc}"
                            ) from exc
                        if text:
                            doc_texts.append(text)
                if doc_texts:
                    body = "\n".join(doc_texts)
                    label = f"[{doc_type} | {doc_date}]" if doc_date else f"[{doc_type}]"
                    parts.append(f"{label}\n{body}")

            combined = "\n\n".join(parts).strip()
            if self.max_chars and len(combined) > self.max_chars:
                combined = combined[:self.max_chars]
            result[case_id] = combined

        return result


def _to_str(val: Any) -> str | None:
    if val is None:
        return None
    if hasattr(val, "value"):
        return str(getattr(val, "value"))
    return str(val)


def _to_float(val: Any) -> float | None:
    if val is None:
        return None
    return float(val)


class VectorIndexer:
    """Coordinates FHIR text extraction, passage embedding, and idempotent vector sink upsert."""

    def __init__(
        self,
        source: Any,
        embedder: Embedder,
        sink: VectorSink,
        grade_lookup: Callable[[str], Any] | None = None,
        *,
        digest_fn: Callable[[str], str] | None = None,
    ) -> None:
        self.source = source
        self.embedder = embedder
        self.sink = sink
        self.grade_lookup = grade_lookup
        self.digest_fn = digest_fn or compute_digest

    @staticmethod
    def _parse_grade(result: Any) -> tuple[str | None, float | None]:
        if result is None:
            return None, None
        if isinstance(result, (tuple, list)):
            grade_val = result[0] if len(result) > 0 else None
            cci_val = result[1] if len(result) > 1 else None
            return _to_str(grade_val), _to_float(cci_val)
        if isinstance(result, dict):
            return _to_str(result.get("grade")), _to_float(result.get("cci"))
        if hasattr(result, "grade"):
            return _to_str(getattr(result, "grade")), _to_float(getattr(result, "cci", None))
        return _to_str(result), None


    def index_all(self, case_ids: Sequence[str] | None = None) -> IndexSummary:
        summary = IndexSummary()
        texts = self.source.texts_by_case()
        if case_ids is not None:
            wanted = set(case_ids)
            texts = {k: v for k, v in texts.items() if k in wanted}

        for case_id in sorted(texts.keys()):
            text = texts[case_id]
            if not text or not text.strip():
                summary.skipped += 1
                continue

            clean_text = text.strip()

            grade: str | None = None
            cci: float | None = None
            if self.grade_lookup is not None:
                try:
                    res = self.grade_lookup(case_id)
                    grade, cci = self._parse_grade(res)
                except Exception as exc:
                    summary.failed += 1
                    summary.errors.append(f"{case_id}: grade lookup error: {exc}")
                    continue

            try:
                vector = self.embedder.embed_passage(clean_text)
            except Exception as exc:
                summary.failed += 1
                summary.errors.append(f"{case_id}: embedding error: {exc}")
                continue

            try:
                digest = self.digest_fn(clean_text)
            except Exception as exc:
                summary.failed += 1
                summary.errors.append(f"{case_id}: digest error: {exc}")
                continue

            try:
                self.sink.upsert(
                    case_id=case_id,
                    vector=vector,
                    grade=grade,
                    cci=cci,
                    digest=digest,
                )
                summary.indexed += 1
            except Exception as exc:
                summary.failed += 1
                summary.errors.append(f"{case_id}: sink upsert error: {exc}")
                continue

        return summary

    def run(self) -> IndexSummary:
        return self.index_all()


__all__ = [
    "Embedder",
    "FhirDocumentSource",
    "IndexSummary",
    "VectorIndexer",
    "VectorSink",
    "compute_digest",
]



