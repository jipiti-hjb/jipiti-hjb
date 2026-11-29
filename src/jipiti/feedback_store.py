"""InterSystems IRIS HNSW vector cache for clinician sign-off feedback precedents.

Derived, rebuildable SQL vector cache (`Jipiti.FeedbackRagCache`) populated from canonical
FHIR clinician sign-off revisions. Explicitly NOT a clinical source of truth; canonical
patient and audit records reside in FHIR R4.
"""

from __future__ import annotations

import importlib
import math
import threading
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from .similarity import DEFAULT_EMBED_DIM, cosine_similarity
from .vector_store import IrisVectorConfig, format_vector_param


@dataclass
class FeedbackRecord:
    """One clinician-verified event or case-level precedent stored in the feedback RAG cache."""

    precedent_id: str
    case_id: str
    event_id: str
    decision: str
    ai_grade: str
    clinician_grade: str
    agreed: bool
    split_tag: str
    event_summary: str
    clinician_comment: str
    digest: str
    updated_at: str
    similarity: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "precedent_id": self.precedent_id,
            "case_id": self.case_id,
            "event_id": self.event_id,
            "decision": self.decision,
            "ai_grade": self.ai_grade,
            "clinician_grade": self.clinician_grade,
            "agreed": self.agreed,
            "split_tag": self.split_tag,
            "event_summary": self.event_summary,
            "clinician_comment": self.clinician_comment,
            "digest": self.digest,
            "updated_at": self.updated_at,
            "similarity": self.similarity,
        }


class FeedbackRagStore(Protocol):
    """Storage protocol for clinician feedback RAG precedents."""

    def upsert(self, record: FeedbackRecord, vector: Sequence[float]) -> None: ...

    def search(
        self,
        vector: Sequence[float],
        *,
        k: int = 3,
        exclude_case_id: str | None = None,
        exclude_splits: Sequence[str] = ("BLIND",),
        exclude_event_ids: Sequence[str] = (),
    ) -> list[FeedbackRecord]: ...

    def list_all(self, limit: int = 100) -> list[FeedbackRecord]: ...

    def count(self) -> int: ...

    def delete_case(self, case_id: str) -> int: ...


def _validate_non_empty(value: str, *, field: str, max_len: int) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    if len(value) > max_len:
        raise ValueError(f"{field} exceeds maximum length of {max_len} characters (got {len(value)})")
    return value


def _validate_k(k: int, *, upper: int = 50) -> int:
    if not isinstance(k, int) or isinstance(k, bool) or k < 1 or k > upper:
        raise ValueError(f"k must be an integer between 1 and {upper}, got {k!r}")
    return k


def _validate_limit(limit: int) -> int:
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 500:
        raise ValueError(f"limit must be an integer between 1 and 500, got {limit!r}")
    return limit


def _normalize_record(record: FeedbackRecord) -> FeedbackRecord:
    precedent_id = _validate_non_empty(record.precedent_id, field="precedent_id", max_len=128)
    case_id = _validate_non_empty(record.case_id, field="case_id", max_len=64)
    event_id = _validate_non_empty(record.event_id, field="event_id", max_len=64)
    decision = _validate_non_empty(record.decision, field="decision", max_len=32)
    split_tag = _validate_non_empty(record.split_tag, field="split_tag", max_len=16)
    updated_at = record.updated_at.strip() if record.updated_at else datetime.now(UTC).isoformat()
    if len(updated_at) > 64:
        raise ValueError(f"updated_at exceeds maximum length of 64 characters (got {len(updated_at)})")
    return FeedbackRecord(
        precedent_id=precedent_id,
        case_id=case_id,
        event_id=event_id,
        decision=decision,
        ai_grade=(record.ai_grade or "")[:8],
        clinician_grade=(record.clinician_grade or "")[:8],
        agreed=bool(record.agreed),
        split_tag=split_tag,
        event_summary=(record.event_summary or "")[:2000],
        clinician_comment=(record.clinician_comment or "")[:2000],
        digest=(record.digest or "")[:64],
        updated_at=updated_at,
        similarity=float(record.similarity),
    )


class IrisFeedbackRagStore:
    """Derived InterSystems IRIS HNSW feedback cache (`Jipiti.FeedbackRagCache`)."""

    def __init__(
        self,
        config: IrisVectorConfig | None = None,
        connect_factory: Callable[[IrisVectorConfig], Any] | None = None,
    ) -> None:
        self.config = config or IrisVectorConfig()
        self.connect_factory = connect_factory
        self._schema_ensured = False
        self._schema_lock = threading.Lock()

    def _ensure_schema_once(self) -> None:
        """Lazily initialize the derived IRIS table/index on first use if startup deferred it."""
        if self._schema_ensured:
            return
        with self._schema_lock:
            if self._schema_ensured:
                return
            self.ensure_schema()

    @contextmanager
    def connection(self) -> Generator[Any, None, None]:
        """Provide a DB-API cursor with autocommit=True and cursor-before-conn teardown."""
        conn = None
        cursor = None
        try:
            if self.connect_factory is not None:
                conn = self.connect_factory(self.config)
            else:
                conn = self._default_connect(self.config)

            with suppress(AttributeError):
                conn.autocommit = True

            cursor = conn.cursor()
            yield cursor
        finally:
            if cursor is not None:
                try:
                    cursor.close()
                finally:
                    cursor = None
            if conn is not None:
                try:
                    conn.close()
                finally:
                    conn = None

    def _default_connect(self, config: IrisVectorConfig) -> Any:
        try:
            iris = importlib.import_module("iris")
        except ImportError as exc:
            raise ImportError(
                "iris driver is required for IrisFeedbackRagStore when connect_factory is not provided. "
                "Install intersystems-iris or inject a connect_factory."
            ) from exc
        return iris.connect(**config.as_connect_kwargs())

    def ensure_schema(self) -> dict[str, bool]:
        """Idempotently ensure Jipiti schema, FeedbackRagCache table, and FeedbackRagHNSWIdx exist."""
        results = {
            "schema_created": False,
            "table_created": False,
            "index_created": False,
        }
        with self.connection() as cursor:
            schema_exists = False
            try:
                cursor.execute(
                    "SELECT COUNT(*) FROM INFORMATION_SCHEMA.SCHEMATA WHERE UPPER(SCHEMA_NAME) = ?",
                    ["JIPITI"],
                )
                row = cursor.fetchone()
                schema_exists = bool(row and row[0] and int(row[0]) > 0)
            except Exception:  # noqa: BLE001
                schema_exists = False

            if not schema_exists:
                with suppress(Exception):
                    cursor.execute("CREATE SCHEMA Jipiti")
                    results["schema_created"] = True

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM INFORMATION_SCHEMA.TABLES
                WHERE UPPER(TABLE_SCHEMA) = ?
                  AND UPPER(TABLE_NAME) = ?
                """,
                ["JIPITI", "FEEDBACKRAGCACHE"],
            )
            row = cursor.fetchone()
            table_exists = bool(row and row[0] and int(row[0]) > 0)

            if not table_exists:
                ddl_table = (
                    "CREATE TABLE Jipiti.FeedbackRagCache ("
                    "PrecedentID VARCHAR(128) PRIMARY KEY, "
                    "CaseID VARCHAR(64) NOT NULL, "
                    "EventID VARCHAR(64) NOT NULL, "
                    f"Embedding VECTOR(DOUBLE, {self.config.dimension}) NOT NULL, "
                    "Decision VARCHAR(32) NOT NULL, "
                    "AiGrade VARCHAR(8), "
                    "ClinicianGrade VARCHAR(8), "
                    "Agreed INTEGER NOT NULL, "
                    "SplitTag VARCHAR(16) NOT NULL, "
                    "EventSummary VARCHAR(2000), "
                    "ClinicianComment VARCHAR(2000), "
                    "Digest VARCHAR(64), "
                    "UpdatedAt VARCHAR(64)"
                    ")"
                )
                cursor.execute(ddl_table)
                results["table_created"] = True

            cursor.execute(
                """
                SELECT COUNT(*)
                FROM INFORMATION_SCHEMA.INDEXES
                WHERE UPPER(TABLE_SCHEMA) = ?
                  AND UPPER(TABLE_NAME) = ?
                  AND UPPER(INDEX_NAME) = ?
                """,
                ["JIPITI", "FEEDBACKRAGCACHE", "FEEDBACKRAGHNSWIDX"],
            )
            row = cursor.fetchone()
            index_exists = bool(row and row[0] and int(row[0]) > 0)

            if not index_exists:
                ddl_index = (
                    "CREATE INDEX FeedbackRagHNSWIdx ON TABLE Jipiti.FeedbackRagCache (Embedding) "
                    "AS HNSW(Distance='Cosine', M=16, efConstruction=200)"
                )
                cursor.execute(ddl_index)
                results["index_created"] = True

        self._schema_ensured = True
        return results

    def upsert(self, record: FeedbackRecord, vector: Sequence[float]) -> None:
        """Upsert one feedback precedent into Jipiti.FeedbackRagCache."""
        normalized = _normalize_record(record)
        vec_param = format_vector_param(vector, self.config.dimension)
        self._ensure_schema_once()

        with self.connection() as cursor:
            cursor.execute(
                "DELETE FROM Jipiti.FeedbackRagCache WHERE PrecedentID = ?",
                [normalized.precedent_id],
            )
            cursor.execute(
                """
                INSERT INTO Jipiti.FeedbackRagCache
                    (PrecedentID, CaseID, EventID, Embedding, Decision, AiGrade, ClinicianGrade,
                     Agreed, SplitTag, EventSummary, ClinicianComment, Digest, UpdatedAt)
                VALUES (?, ?, ?, TO_VECTOR(?, DOUBLE), ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    normalized.precedent_id,
                    normalized.case_id,
                    normalized.event_id,
                    vec_param,
                    normalized.decision,
                    normalized.ai_grade,
                    normalized.clinician_grade,
                    1 if normalized.agreed else 0,
                    normalized.split_tag,
                    normalized.event_summary,
                    normalized.clinician_comment,
                    normalized.digest,
                    normalized.updated_at,
                ],
            )

    def search(
        self,
        vector: Sequence[float],
        *,
        k: int = 3,
        exclude_case_id: str | None = None,
        exclude_splits: Sequence[str] = ("BLIND",),
        exclude_event_ids: Sequence[str] = (),
    ) -> list[FeedbackRecord]:
        """Search top-k nearest clinician feedback precedents by cosine similarity."""
        valid_k = _validate_k(k)
        vec_param = format_vector_param(vector, self.config.dimension)
        self._ensure_schema_once()

        where_clauses: list[str] = []
        where_params: list[Any] = []
        if exclude_case_id is not None and exclude_case_id.strip():
            where_clauses.append("CaseID <> ?")
            where_params.append(exclude_case_id)

        cleaned_splits = [split.strip() for split in exclude_splits if split and split.strip()]
        if cleaned_splits:
            placeholders = ", ".join("?" for _ in cleaned_splits)
            where_clauses.append(f"SplitTag NOT IN ({placeholders})")
            where_params.extend(cleaned_splits)

        cleaned_events = [event_id.strip() for event_id in exclude_event_ids if event_id and event_id.strip()]
        if cleaned_events:
            placeholders = ", ".join("?" for _ in cleaned_events)
            where_clauses.append(f"EventID NOT IN ({placeholders})")
            where_params.extend(cleaned_events)

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
        sql = f"""
        SELECT TOP ? PrecedentID, CaseID, EventID, Decision, AiGrade, ClinicianGrade,
               Agreed, SplitTag, EventSummary, ClinicianComment, Digest, UpdatedAt,
               VECTOR_COSINE(Embedding, TO_VECTOR(?, DOUBLE)) AS Sim
        FROM Jipiti.FeedbackRagCache
        {where_sql}
        ORDER BY Sim DESC
        """
        with self.connection() as cursor:
            cursor.execute(sql, [valid_k, vec_param, *where_params])
            rows = cursor.fetchall() or []

        return [self._row_to_record(row, with_similarity=True) for row in rows]

    def list_all(self, limit: int = 100) -> list[FeedbackRecord]:
        """List stored clinician feedback precedents ordered by most recent update."""
        valid_limit = _validate_limit(limit)
        self._ensure_schema_once()
        sql = """
        SELECT TOP ? PrecedentID, CaseID, EventID, Decision, AiGrade, ClinicianGrade,
               Agreed, SplitTag, EventSummary, ClinicianComment, Digest, UpdatedAt
        FROM Jipiti.FeedbackRagCache
        ORDER BY UpdatedAt DESC, PrecedentID ASC
        """
        with self.connection() as cursor:
            cursor.execute(sql, [valid_limit])
            rows = cursor.fetchall() or []

        return [self._row_to_record(row, with_similarity=False) for row in rows]

    def count(self) -> int:
        """Return total number of indexed clinician feedback precedents."""
        self._ensure_schema_once()
        with self.connection() as cursor:
            cursor.execute("SELECT COUNT(*) FROM Jipiti.FeedbackRagCache WHERE PrecedentID IS NOT NULL")
            row = cursor.fetchone()
            if not row:
                return 0
            val = next(iter(row.values()), 0) if isinstance(row, dict) else row[0]
            return int(val or 0)

    def delete_case(self, case_id: str) -> int:
        """Delete all feedback precedents for a case and return the deleted row count."""
        valid_cid = _validate_non_empty(case_id, field="case_id", max_len=64)
        self._ensure_schema_once()
        with self.connection() as cursor:
            cursor.execute("DELETE FROM Jipiti.FeedbackRagCache WHERE CaseID = ?", [valid_cid])
            rowcount = getattr(cursor, "rowcount", 0)
            return int(rowcount) if isinstance(rowcount, int) and rowcount > 0 else 0

    @staticmethod
    def _row_to_record(row: Any, *, with_similarity: bool) -> FeedbackRecord:
        if isinstance(row, dict):
            return FeedbackRecord(
                precedent_id=str(row.get("PrecedentID", "")),
                case_id=str(row.get("CaseID", "")),
                event_id=str(row.get("EventID", "")),
                decision=str(row.get("Decision", "")),
                ai_grade=str(row.get("AiGrade", "") or ""),
                clinician_grade=str(row.get("ClinicianGrade", "") or ""),
                agreed=bool(int(row.get("Agreed", 0) or 0)),
                split_tag=str(row.get("SplitTag", "") or ""),
                event_summary=str(row.get("EventSummary", "") or ""),
                clinician_comment=str(row.get("ClinicianComment", "") or ""),
                digest=str(row.get("Digest", "") or ""),
                updated_at=str(row.get("UpdatedAt", "") or ""),
                similarity=float(row.get("Sim", 0.0) or 0.0) if with_similarity else 0.0,
            )
        sim = float(row[12]) if with_similarity and len(row) > 12 and row[12] is not None else 0.0
        return FeedbackRecord(
            precedent_id=str(row[0]),
            case_id=str(row[1]),
            event_id=str(row[2]),
            decision=str(row[3]),
            ai_grade=str(row[4] or ""),
            clinician_grade=str(row[5] or ""),
            agreed=bool(int(row[6] or 0)),
            split_tag=str(row[7] or ""),
            event_summary=str(row[8] or ""),
            clinician_comment=str(row[9] or ""),
            digest=str(row[10] or ""),
            updated_at=str(row[11] or ""),
            similarity=sim,
        )


class InMemoryFeedbackRagStore:
    """In-memory feedback RAG store using exact pure-Python cosine similarity."""

    def __init__(self, dim: int = DEFAULT_EMBED_DIM) -> None:
        self.dim = dim
        self._entries: dict[str, tuple[FeedbackRecord, list[float]]] = {}

    def ensure_schema(self) -> dict[str, bool]:
        return {"schema_created": False, "table_created": False, "index_created": False}

    def upsert(self, record: FeedbackRecord, vector: Sequence[float]) -> None:
        normalized = _normalize_record(record)
        if len(vector) != self.dim:
            raise ValueError(f"Expected {self.dim}-dim vector, got {len(vector)}")
        vec = [float(x) for x in vector]
        for value in vec:
            if not math.isfinite(value):
                raise ValueError(f"Vector contains non-finite value (NaN or Inf): {value}")
        self._entries[normalized.precedent_id] = (replace(normalized, similarity=0.0), vec)

    def search(
        self,
        vector: Sequence[float],
        *,
        k: int = 3,
        exclude_case_id: str | None = None,
        exclude_splits: Sequence[str] = ("BLIND",),
        exclude_event_ids: Sequence[str] = (),
    ) -> list[FeedbackRecord]:
        valid_k = _validate_k(k)
        if len(vector) != self.dim:
            raise ValueError(f"Expected {self.dim}-dim vector, got {len(vector)}")
        q_vec = [float(x) for x in vector]
        excluded_splits = {split.strip().upper() for split in exclude_splits if split and split.strip()}
        excluded_events = {
            event_id.strip() for event_id in exclude_event_ids if event_id and event_id.strip()
        }

        matches: list[FeedbackRecord] = []
        for record, stored_vec in self._entries.values():
            if exclude_case_id and record.case_id == exclude_case_id:
                continue
            if record.split_tag.upper() in excluded_splits:
                continue
            if record.event_id in excluded_events:
                continue
            try:
                score = cosine_similarity(q_vec, stored_vec)
            except ValueError:
                continue
            matches.append(replace(record, similarity=score))

        matches.sort(key=lambda item: (-item.similarity, item.precedent_id))
        return matches[:valid_k]

    def list_all(self, limit: int = 100) -> list[FeedbackRecord]:
        valid_limit = _validate_limit(limit)
        records = [replace(record, similarity=0.0) for record, _ in self._entries.values()]
        records.sort(key=lambda item: (item.updated_at, item.precedent_id), reverse=True)
        return records[:valid_limit]

    def count(self) -> int:
        return len(self._entries)

    def delete_case(self, case_id: str) -> int:
        valid_cid = _validate_non_empty(case_id, field="case_id", max_len=64)
        to_delete = [pid for pid, (rec, _) in self._entries.items() if rec.case_id == valid_cid]
        for pid in to_delete:
            del self._entries[pid]
        return len(to_delete)


__all__ = [
    "FeedbackRagStore",
    "FeedbackRecord",
    "InMemoryFeedbackRagStore",
    "IrisFeedbackRagStore",
]
