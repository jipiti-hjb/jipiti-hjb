"""Automatic clinician feedback RAG service over a derived IRIS HNSW cache.

Indexes clinician sign-off decisions (both approvals and overrides) from canonical FHIR
revisions and retrieves similar clinician-verified precedents for Stage 2 event grading.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from .events import assemble_events
from .feedback_store import FeedbackRagStore, FeedbackRecord
from .models import (
    EVENT_FINDING_KINDS,
    EventReviewDecision,
    Finding,
    FindingKind,
    QualityAssessment,
    RagPrecedent,
)

LOGGER = logging.getLogger(__name__)
MAX_PASSAGE_CHARS = 2000
DEFAULT_SPLIT_MANIFEST = Path(__file__).resolve().parents[2] / "data" / "split_manifest.json"


class FeedbackEmbedder(Protocol):
    def embed_passage(self, text: str) -> Sequence[float]: ...

    def embed_query(self, text: str) -> Sequence[float]: ...


def event_passage(
    findings: Sequence[Finding],
    finding_ids: Sequence[str],
    *,
    max_chars: int = MAX_PASSAGE_CHARS,
) -> str:
    """Build a deterministic embedding passage for one complication event plus relevant context."""
    target_ids = set(finding_ids)
    selected = [
        finding
        for finding in findings
        if finding.finding_id in target_ids
        or (
            finding.kind == FindingKind.CONTEXT
            and (
                not finding.target_finding_ids
                or any(target in target_ids for target in finding.target_finding_ids)
            )
        )
    ]
    selected.sort(
        key=lambda finding: (
            finding.day_offset if finding.day_offset is not None else 9999,
            finding.finding_id,
        )
    )
    lines: list[str] = []
    for finding in selected:
        header = (
            f"[{finding.kind.value} D{finding.day_offset:+d}]"
            if finding.day_offset is not None
            else f"[{finding.kind.value}]"
        )
        lines.append(f"{header} {finding.content} — {finding.why}")
    return "\n".join(lines)[:max_chars]


def load_split_tags(manifest_path: str | Path | None = None) -> dict[str, str]:
    """Load case_id -> split tag (DEV/CALIBRATION/BLIND) mapping from split_manifest.json.

    Resolution order:
    1. Explicit `manifest_path` argument (raises FileNotFoundError if absent).
    2. `JIPITI_SPLIT_MANIFEST` environment variable (raises FileNotFoundError if absent).
    3. `DEFAULT_SPLIT_MANIFEST` (source tree) or `Path.cwd() / "data/split_manifest.json"`.
       Logs a prominent warning and returns `{}` if neither implicit path exists.
    """
    if manifest_path is not None:
        path = Path(manifest_path)
        if not path.is_file():
            raise FileNotFoundError(f"Split manifest not found: {path}")
    else:
        env_path = os.getenv("JIPITI_SPLIT_MANIFEST", "").strip()
        if env_path:
            path = Path(env_path)
            if not path.is_file():
                raise FileNotFoundError(f"Configured JIPITI_SPLIT_MANIFEST does not exist: {path}")
        else:
            candidates = (DEFAULT_SPLIT_MANIFEST, Path.cwd() / "data" / "split_manifest.json")
            found = next((candidate for candidate in candidates if candidate.is_file()), None)
            if found is None:
                LOGGER.warning(
                    "Split manifest not found (checked %s); all cases will default to "
                    "split_tag='PROD' and BLIND split exclusion will not apply.",
                    ", ".join(str(candidate) for candidate in candidates),
                )
                return {}
            path = found
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        LOGGER.warning("Could not load split manifest from %s: %s", path, error)
        return {}
    cases = payload.get("cases")
    if not isinstance(cases, dict):
        return {}
    tags: dict[str, str] = {}
    for case_id, entry in cases.items():
        if isinstance(entry, dict) and isinstance(entry.get("split"), str):
            tags[str(case_id)] = entry["split"].strip().upper()
    return tags


class FeedbackRagService:
    """Indexes clinician sign-offs and retrieves verified precedents for Stage 2 grading."""

    def __init__(
        self,
        embedder: FeedbackEmbedder,
        store: FeedbackRagStore,
        *,
        exclude_blind: bool = True,
        split_manifest_path: str | Path | None = None,
    ) -> None:
        self.embedder = embedder
        self.store = store
        self.exclude_blind = exclude_blind
        self._split_tags = load_split_tags(split_manifest_path)

    def split_tag_for(self, case_id: str) -> str:
        """Return ADR-0002 split tag for a case id, defaulting to PROD."""
        return self._split_tags.get(case_id, "PROD")

    def index_signoff(
        self,
        previous: QualityAssessment,
        revised: QualityAssessment,
        signoff: Any,
    ) -> int:
        """Index clinician-verified event or case-level precedents after sign-off."""
        case_id = revised.case_id
        split_tag = self.split_tag_for(case_id)
        updated_at = datetime.now(UTC).isoformat()

        action = getattr(signoff, "action", None)
        if not action:
            action = "select" if previous.grade == revised.grade else "correct"
        signoff_comment = str(getattr(signoff, "comment_cs", "") or "").strip()

        events = list(previous.events)
        if not events and any(finding.kind in EVENT_FINDING_KINDS for finding in previous.findings):
            events = assemble_events(previous.findings)

        reviews_by_event = {review.event_id: review for review in revised.event_reviews}
        indexed = 0

        if events:
            for event in events:
                passage = event_passage(previous.findings, event.finding_ids)
                if not passage.strip():
                    continue
                ai_grade = event.assessment.grade.value if event.assessment.grade is not None else ""
                review = reviews_by_event.get(event.event_id)
                if action == "amend" and len(events) == 1 and revised.grade is not None:
                    # On single-event amendment, the new case-level revised.grade overrides
                    # any stale v2 per-event review carried forward on the Composition.
                    decision = "case_correct"
                    clinician_grade = revised.grade.value
                    comment = (signoff_comment or revised.explanation_cs).strip()
                    agreed = bool(ai_grade) and bool(clinician_grade) and clinician_grade == ai_grade
                elif review is not None:
                    decision = review.decision.value
                    if review.decision == EventReviewDecision.DISMISSED:
                        clinician_grade = "0"
                    elif review.decision == EventReviewDecision.NEEDS_INFORMATION:
                        clinician_grade = review.grade.value if review.grade is not None else ""
                    elif review.grade is not None:
                        clinician_grade = review.grade.value
                    elif len(events) == 1 and revised.grade is not None:
                        clinician_grade = revised.grade.value
                    else:
                        clinician_grade = ai_grade
                    comment = (review.comment or signoff_comment).strip()
                    agreed = (
                        review.decision == EventReviewDecision.CONFIRMED
                        and bool(ai_grade)
                        and bool(clinician_grade)
                        and clinician_grade == ai_grade
                    )
                else:
                    if len(events) > 1 and action != "select":
                        # Case-level override/amend on a multi-event case without per-event review:
                        # skip rather than fabricating clinician_grade = ai_grade with agreed=True.
                        continue
                    decision = "case_select" if action == "select" else "case_correct"
                    clinician_grade = (
                        revised.grade.value if (len(events) == 1 and revised.grade is not None) else ai_grade
                    )
                    if not clinician_grade:
                        continue
                    comment = (signoff_comment or revised.explanation_cs).strip()
                    agreed = bool(ai_grade) and bool(clinician_grade) and clinician_grade == ai_grade

                vector = list(self.embedder.embed_passage(passage))
                digest = hashlib.sha256(passage.strip().encode("utf-8")).hexdigest()
                record = FeedbackRecord(
                    precedent_id=f"{case_id}:{event.event_id}",
                    case_id=case_id,
                    event_id=event.event_id,
                    decision=decision,
                    ai_grade=ai_grade,
                    clinician_grade=clinician_grade,
                    agreed=agreed,
                    split_tag=split_tag,
                    event_summary=passage[:MAX_PASSAGE_CHARS],
                    clinician_comment=comment[:MAX_PASSAGE_CHARS],
                    digest=digest,
                    updated_at=updated_at,
                )
                self.store.upsert(record, vector)
                indexed += 1
            return indexed

        # Zero-event fallback (e.g., Grade 0 approval or correction without deviation/intervention findings).
        passage = (
            event_passage(previous.findings, [f.finding_id for f in previous.findings])
            if previous.findings
            else ""
        )
        if not passage.strip():
            passage = (previous.explanation_cs or "").strip()[:MAX_PASSAGE_CHARS]
        if not passage.strip():
            return 0

        ai_grade = previous.grade.value if previous.grade is not None else ""
        clinician_grade = revised.grade.value if revised.grade is not None else ""
        decision = "case_select" if action == "select" else "case_correct"
        comment = (signoff_comment or revised.explanation_cs).strip()
        agreed = bool(ai_grade) and bool(clinician_grade) and clinician_grade == ai_grade

        vector = list(self.embedder.embed_passage(passage))
        digest = hashlib.sha256(passage.strip().encode("utf-8")).hexdigest()
        record = FeedbackRecord(
            precedent_id=f"{case_id}:CASE",
            case_id=case_id,
            event_id="CASE",
            decision=decision,
            ai_grade=ai_grade,
            clinician_grade=clinician_grade,
            agreed=agreed,
            split_tag=split_tag,
            event_summary=passage[:MAX_PASSAGE_CHARS],
            clinician_comment=comment[:MAX_PASSAGE_CHARS],
            digest=digest,
            updated_at=updated_at,
        )
        self.store.upsert(record, vector)
        return 1

    def retrieve_for_event(
        self,
        findings: Sequence[Finding],
        finding_ids: Sequence[str],
        *,
        exclude_case_id: str | None = None,
        k: int = 3,
        min_similarity: float = 0.55,
    ) -> list[RagPrecedent]:
        """Retrieve clinician-verified precedents similar to the given event."""
        query_text = event_passage(findings, finding_ids)
        if not query_text.strip():
            return []
        vector = list(self.embedder.embed_query(query_text))
        exclude_splits: tuple[str, ...] = ("BLIND",) if self.exclude_blind else ()
        matches = self.store.search(
            vector,
            k=k,
            exclude_case_id=exclude_case_id,
            exclude_splits=exclude_splits,
            exclude_event_ids=("CASE",),
        )
        precedents: list[RagPrecedent] = []
        for match in matches:
            if match.similarity < min_similarity:
                continue
            precedents.append(
                RagPrecedent(
                    precedent_id=match.precedent_id,
                    case_id=match.case_id,
                    event_id=match.event_id,
                    similarity=max(-1.0, min(1.0, float(match.similarity))),
                    decision=match.decision,
                    ai_grade=match.ai_grade or None,
                    clinician_grade=match.clinician_grade or None,
                    comment=match.clinician_comment,
                    event_summary=match.event_summary,
                )
            )
        return precedents

    def list_feedback(self, limit: int = 100) -> list[dict[str, Any]]:
        """List stored clinician feedback records as JSON-serializable dicts."""
        return [record.to_dict() for record in self.store.list_all(limit=limit)]

    def count(self) -> int:
        """Return count of indexed feedback precedents."""
        return int(self.store.count())


__all__ = [
    "DEFAULT_SPLIT_MANIFEST",
    "MAX_PASSAGE_CHARS",
    "FeedbackEmbedder",
    "FeedbackRagService",
    "event_passage",
    "load_split_tags",
]
