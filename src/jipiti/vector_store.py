"""InterSystems IRIS HNSW vector cache adapter.

Derived, rebuildable SQL vector cache for canonical FHIR records.
Explicitly NOT a clinical source of truth; canonical patient data resides in FHIR.
"""

from __future__ import annotations

import math
import os
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable, Iterator, Sequence

from .models import CDGrade
from .similarity import DEFAULT_EMBED_DIM


@dataclass
class IrisVectorConfig:
    """Connection and vector configuration for InterSystems IRIS Vector Cache."""

    host: str = "iris-fhir"
    port: int = 1972
    namespace: str = "FHIRSERVER"
    username: str = "SuperUser"
    password: str = ""
    dimension: int = DEFAULT_EMBED_DIM

    def as_connect_kwargs(self) -> dict[str, Any]:
        """Return keyword arguments for iris.connect()."""
        return {
            "hostname": self.host,
            "port": self.port,
            "namespace": self.namespace,
            "username": self.username,
            "password": self.password,
        }

    @classmethod
    def from_env(cls) -> IrisVectorConfig:
        """Create configuration from environment variables with compose defaults."""
        return cls(
            host=os.environ.get("IRIS_HOST", "iris-fhir"),
            port=int(os.environ.get("IRIS_PORT", "1972")),
            namespace=os.environ.get("IRIS_NAMESPACE", "FHIRSERVER"),
            username=os.environ.get("IRIS_USERNAME", os.environ.get("JIPITI_IRIS_USER", "SuperUser")),
            password=os.environ.get("IRIS_PASSWORD", os.environ.get("JIPITI_IRIS_PASSWORD", "")),
            dimension=int(os.environ.get("IRIS_VECTOR_DIM", str(DEFAULT_EMBED_DIM))),
        )


@dataclass
class VectorMatch:
    """A scored vector match result from an IRIS vector index lookup."""

    case_id: str
    score: float
    grade: str = ""
    cci: float = 0.0
    digest: str = ""
    updated_at: str = ""

    @property
    def item_id(self) -> str:
        """Compatibility alias matching similarity.SimilarityMatch."""
        return self.case_id

    @property
    def similarity(self) -> float:
        """Compatibility alias matching score."""
        return self.score

    @property
    def cci_score(self) -> float:
        """Compatibility alias for cci."""
        return self.cci

    @property
    def metadata(self) -> dict[str, Any]:
        """Dictionary representation of case metadata."""
        return {
            "grade": self.grade,
            "cci": self.cci,
            "digest": self.digest,
            "updated_at": self.updated_at,
        }

    def __getitem__(self, key: str) -> Any:
        """Dict-like access for compatibility with endpoint consumers."""
        if key in ("case_id", "id"):
            return self.case_id
        if key in ("score", "similarity"):
            return self.score
        if key == "grade":
            return self.grade
        if key in ("cci", "cci_score"):
            return self.cci
        if key == "digest":
            return self.digest
        if key == "updated_at":
            return self.updated_at
        raise KeyError(key)

    def to_dict(self) -> dict[str, Any]:
        """Convert match to dictionary."""
        return {
            "case_id": self.case_id,
            "score": self.score,
            "similarity": self.score,
            "grade": self.grade,
            "cci": self.cci,
            "digest": self.digest,
            "updated_at": self.updated_at,
        }


def format_vector_param(vector: Sequence[float], expected_dim: int = DEFAULT_EMBED_DIM) -> str:
    """Validate and format a float vector into a string literal for IRIS TO_VECTOR(?, DOUBLE).

    Validates:
    - Vector length exactly matches expected_dim.
    - All elements are finite numbers (no NaN or Inf).
    """
    if vector is None:
        raise ValueError("vector cannot be None")
    if len(vector) != expected_dim:
        raise ValueError(f"Expected {expected_dim}-dim vector, got {len(vector)}")
    formatted: list[float] = []
    for x in vector:
        try:
            fx = float(x)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Vector contains invalid element: {x!r}") from exc
        if not math.isfinite(fx):
            raise ValueError(f"Vector contains non-finite value (NaN or Inf): {fx}")
        formatted.append(fx)
    return str(formatted)


def _validate_k(k: int) -> int:
    if not isinstance(k, int) or isinstance(k, bool):
        raise ValueError(f"k must be an integer between 1 and 50, got {k!r}")
    if k < 1 or k > 50:
        raise ValueError(f"k must be between 1 and 50, got {k}")
    return k


def _validate_case_id(case_id: str) -> str:
    if not isinstance(case_id, str) or not case_id.strip():
        raise ValueError("case_id must be a non-empty string")
    if len(case_id) > 64:
        raise ValueError(f"case_id exceeds maximum length of 64 characters (got {len(case_id)})")
    return case_id


def _validate_digest(digest: str | None) -> str:
    if digest is None:
        return ""
    d_str = str(digest)
    if len(d_str) > 4000:
        raise ValueError(f"Digest exceeds maximum length of 4000 characters (got {len(d_str)})")
    return d_str


def _validate_grade(grade: str | CDGrade | None) -> str:
    if grade is None:
        return ""
    if isinstance(grade, CDGrade):
        g_str = grade.value
    else:
        g_str = str(grade)
    if len(g_str) > 8:
        raise ValueError(f"grade exceeds maximum length of 8 characters (got {len(g_str)})")
    return g_str


def _validate_cci(cci: float | int | None) -> float:
    if cci is None:
        return 0.0
    try:
        val = float(cci)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Invalid cci score: {cci!r}") from exc
    if not math.isfinite(val):
        raise ValueError(f"cci score must be finite: {val}")
    return val


class IrisVectorStore:
    """Derived InterSystems IRIS HNSW vector cache adapter.

    Maintains a rebuildable secondary index in IRIS SQL (`Jipiti.VectorCache`)
    with an HNSW cosine index for fast case similarity search.
    This store is explicitly NOT a clinical source of truth; canonical state
    lives in FHIR.
    """

    def __init__(
        self,
        config: IrisVectorConfig | None = None,
        connect_factory: Callable[[IrisVectorConfig], Any] | None = None,
    ) -> None:
        self.config = config or IrisVectorConfig()
        self.connect_factory = connect_factory

    @contextmanager
    def connection(self) -> Iterator[Any]:
        """Provide a DB-API cursor with autocommit=True and cursor-before-conn teardown."""
        conn = None
        cursor = None
        try:
            if self.connect_factory is not None:
                conn = self.connect_factory(self.config)
            else:
                conn = self._default_connect(self.config)

            try:
                conn.autocommit = True
            except AttributeError:
                pass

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
            import iris  # type: ignore[import-not-found,import-untyped]
        except ImportError as exc:
            raise ImportError(
                "iris driver is required for IrisVectorStore when connect_factory is not provided. "
                "Install intersystems-iris or inject a connect_factory."
            ) from exc
        return iris.connect(**config.as_connect_kwargs())

    def ensure_schema(self) -> dict[str, bool]:
        """Idempotently ensure Jipiti schema, VectorCache table, and VectorHNSWIdx exist."""
        results = {
            "schema_created": False,
            "table_created": False,
            "index_created": False,
        }
        with self.connection() as cursor:
            # 1. Check schema
            schema_exists = False
            try:
                cursor.execute(
                    "SELECT COUNT(*) FROM INFORMATION_SCHEMA.SCHEMATA WHERE UPPER(SCHEMA_NAME) = ?",
                    ["JIPITI"],
                )
                row = cursor.fetchone()
                schema_exists = bool(row and row[0] and int(row[0]) > 0)
            except Exception:
                schema_exists = False

            if not schema_exists:
                try:
                    cursor.execute("CREATE SCHEMA Jipiti")
                    results["schema_created"] = True
                except Exception:
                    pass

            # 2. Check table
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM INFORMATION_SCHEMA.TABLES
                WHERE UPPER(TABLE_SCHEMA) = ?
                  AND UPPER(TABLE_NAME) = ?
                """,
                ["JIPITI", "VECTORCACHE"],
            )
            row = cursor.fetchone()
            table_exists = bool(row and row[0] and int(row[0]) > 0)

            if not table_exists:
                ddl_table = (
                    f"CREATE TABLE Jipiti.VectorCache ("
                    f"CaseID VARCHAR(64) PRIMARY KEY, "
                    f"Embedding VECTOR(DOUBLE, {self.config.dimension}), "
                    f"Grade VARCHAR(8), "
                    f"CCIScore DOUBLE, "
                    f"Digest VARCHAR(4000), "
                    f"UpdatedAt VARCHAR(64)"
                    f")"
                )
                cursor.execute(ddl_table)
                results["table_created"] = True

            # 3. Check HNSW index
            cursor.execute(
                """
                SELECT COUNT(*)
                FROM INFORMATION_SCHEMA.INDEXES
                WHERE UPPER(TABLE_SCHEMA) = ?
                  AND UPPER(TABLE_NAME) = ?
                  AND UPPER(INDEX_NAME) = ?
                """,
                ["JIPITI", "VECTORCACHE", "VECTORHNSWIDX"],
            )
            row = cursor.fetchone()
            index_exists = bool(row and row[0] and int(row[0]) > 0)

            if not index_exists:
                ddl_index = (
                    "CREATE INDEX VectorHNSWIdx ON TABLE Jipiti.VectorCache (Embedding) "
                    "AS HNSW(Distance='Cosine', M=16, efConstruction=200)"
                )
                cursor.execute(ddl_index)
                results["index_created"] = True

        return results

    def upsert(
        self,
        case_id: str,
        vector: Sequence[float],
        grade: str | CDGrade = "",
        cci: float = 0.0,
        digest: str = "",
        updated_at: str | None = None,
    ) -> None:
        """Upsert a derived case vector record into Jipiti.VectorCache.

        Parameters:
        - case_id: Unique case identifier (max 64 chars).
        - vector: Dense embedding vector matching config.dimension with finite values.
        - grade: Clavien-Dindo grade string or CDGrade enum (max 8 chars).
        - cci: Comprehensive Complication Index score.
        - digest: Clinical summary snippet (max 4000 chars, no raw full EHR dump).
        - updated_at: ISO-8601 timestamp string (defaults to current UTC time).
        """
        valid_cid = _validate_case_id(case_id)
        vec_param = format_vector_param(vector, self.config.dimension)
        grade_str = _validate_grade(grade)
        cci_val = _validate_cci(cci)
        digest_str = _validate_digest(digest)

        if updated_at is None:
            updated_at_str = datetime.now(timezone.utc).isoformat()
        else:
            updated_at_str = str(updated_at)
            if len(updated_at_str) > 64:
                raise ValueError(f"updated_at exceeds 64 characters (got {len(updated_at_str)})")

        with self.connection() as cursor:
            cursor.execute("DELETE FROM Jipiti.VectorCache WHERE CaseID = ?", [valid_cid])
            cursor.execute(
                """
                INSERT INTO Jipiti.VectorCache
                    (CaseID, Embedding, Grade, CCIScore, Digest, UpdatedAt)
                VALUES (?, TO_VECTOR(?, DOUBLE), ?, ?, ?, ?)
                """,
                [valid_cid, vec_param, grade_str, cci_val, digest_str, updated_at_str],
            )

    def search(
        self,
        vector: Sequence[float],
        k: int = 5,
    ) -> list[VectorMatch]:
        """Search top-k nearest cases by cosine similarity using TO_VECTOR(?, DOUBLE)."""
        valid_k = _validate_k(k)
        vec_param = format_vector_param(vector, self.config.dimension)

        sql = """
        SELECT TOP ? CaseID, Grade, CCIScore, Digest, UpdatedAt,
               VECTOR_COSINE(Embedding, TO_VECTOR(?, DOUBLE)) AS Sim
        FROM Jipiti.VectorCache
        ORDER BY Sim DESC
        """
        with self.connection() as cursor:
            cursor.execute(sql, [valid_k, vec_param])
            rows = cursor.fetchall() or []

        return [self._row_to_match(r) for r in rows]

    def nearest(
        self,
        case_id: str,
        k: int = 5,
    ) -> list[VectorMatch]:
        """Find top-k nearest cases using a novel SQL self-join, excluding the source case."""
        valid_cid = _validate_case_id(case_id)
        valid_k = _validate_k(k)

        sql = """
        SELECT TOP ? c.CaseID, c.Grade, c.CCIScore, c.Digest, c.UpdatedAt,
               VECTOR_COSINE(c.Embedding, q.Embedding) AS Sim
        FROM Jipiti.VectorCache c,
             (SELECT Embedding FROM Jipiti.VectorCache WHERE CaseID = ?) q
        WHERE c.CaseID <> ?
        ORDER BY Sim DESC
        """
        with self.connection() as cursor:
            cursor.execute(sql, [valid_k, valid_cid, valid_cid])
            rows = cursor.fetchall() or []

        return [self._row_to_match(r) for r in rows]

    def count(self) -> int:
        """Return total number of cached vector records."""
        with self.connection() as cursor:
            cursor.execute("SELECT COUNT(*) FROM Jipiti.VectorCache WHERE CaseID IS NOT NULL")
            row = cursor.fetchone()
            if not row:
                return 0
            if isinstance(row, dict):
                val = next(iter(row.values()), 0)
            else:
                val = row[0]
            return int(val or 0)

    def update_metadata(self, case_id: str, grade: str | CDGrade, cci: float) -> None:
        valid_cid = _validate_case_id(case_id)
        grade_str = _validate_grade(grade)
        cci_val = _validate_cci(cci)
        updated_at = datetime.now(timezone.utc).isoformat()
        with self.connection() as cursor:
            cursor.execute(
                "UPDATE Jipiti.VectorCache SET Grade = ?, CCIScore = ?, UpdatedAt = ? WHERE CaseID = ?",
                [grade_str, cci_val, updated_at, valid_cid],
            )

    def delete(self, case_id: str) -> bool:
        """Delete a vector cache record by case_id."""
        valid_cid = _validate_case_id(case_id)
        with self.connection() as cursor:
            cursor.execute("DELETE FROM Jipiti.VectorCache WHERE CaseID = ?", [valid_cid])
            rowcount = getattr(cursor, "rowcount", -1)
            return rowcount > 0 if rowcount >= 0 else True

    @staticmethod
    def _row_to_match(row: Any) -> VectorMatch:
        if isinstance(row, dict):
            return VectorMatch(
                case_id=str(row.get("CaseID", "")),
                score=float(row.get("Sim", 0.0) or 0.0),
                grade=str(row.get("Grade", "") or ""),
                cci=float(row.get("CCIScore", 0.0) or 0.0),
                digest=str(row.get("Digest", "") or ""),
                updated_at=str(row.get("UpdatedAt", "") or ""),
            )
        return VectorMatch(
            case_id=str(row[0]),
            grade=str(row[1] or ""),
            cci=float(row[2] or 0.0),
            digest=str(row[3] or ""),
            updated_at=str(row[4] or ""),
            score=float(row[5]),
        )


IrisVectorCache = IrisVectorStore

__all__ = [
    "IrisVectorConfig",
    "VectorMatch",
    "IrisVectorStore",
    "IrisVectorCache",
    "format_vector_param",
]
