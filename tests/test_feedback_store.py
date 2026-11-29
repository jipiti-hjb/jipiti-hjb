"""Tests for IRIS and in-memory feedback RAG vector stores.

Runs completely offline without requiring the IRIS DB-API driver.
"""

from __future__ import annotations

import json
import math
import unittest
from collections.abc import Sequence
from typing import Any

from jipiti.feedback_store import (
    FeedbackRecord,
    InMemoryFeedbackRagStore,
    IrisFeedbackRagStore,
)
from jipiti.similarity import cosine_similarity
from jipiti.vector_store import IrisVectorConfig


def _unit_vec(index: int, dim: int = 8) -> list[float]:
    vec = [0.0] * dim
    vec[index % dim] = 1.0
    return vec


def _make_record(
    *,
    case_id: str = "CASE-001",
    event_id: str = "E1",
    decision: str = "confirmed",
    ai_grade: str = "IIIb",
    clinician_grade: str = "IIIb",
    agreed: bool = True,
    split_tag: str = "DEV",
    event_summary: str = "[deviation D+4] Kolekce — odchylka",
    clinician_comment: str = "Potvrzeno lékařem.",
    digest: str = "a" * 64,
    updated_at: str = "2026-01-01T10:00:00+00:00",
) -> FeedbackRecord:
    return FeedbackRecord(
        precedent_id=f"{case_id}:{event_id}",
        case_id=case_id,
        event_id=event_id,
        decision=decision,
        ai_grade=ai_grade,
        clinician_grade=clinician_grade,
        agreed=agreed,
        split_tag=split_tag,
        event_summary=event_summary,
        clinician_comment=clinician_comment,
        digest=digest,
        updated_at=updated_at,
    )


class _FakeFeedbackCursor:
    def __init__(self, db: _FakeFeedbackDB) -> None:
        self.db = db
        self.closed = False
        self._results: list[tuple[Any, ...]] = []
        self._idx = 0
        self.rowcount = 0

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        if self.closed:
            raise RuntimeError("Cannot execute on closed cursor")
        self._results, self.rowcount = self.db.execute_sql(sql, list(params) if params else [])
        self._idx = 0

    def fetchone(self) -> tuple[Any, ...] | None:
        if self._idx < len(self._results):
            row = self._results[self._idx]
            self._idx += 1
            return row
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        rem = self._results[self._idx :]
        self._idx = len(self._results)
        return rem

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.db.events.append("cursor_close")


class _FakeFeedbackConnection:
    def __init__(self, db: _FakeFeedbackDB) -> None:
        self.db = db
        self.autocommit = False
        self.closed = False
        self._cursor: _FakeFeedbackCursor | None = None

    def cursor(self) -> _FakeFeedbackCursor:
        self._cursor = _FakeFeedbackCursor(self.db)
        self.db.events.append("cursor_open")
        return self._cursor

    def close(self) -> None:
        if not self.closed:
            if self._cursor is not None and not self._cursor.closed:
                self.db.events.append("cursor_still_open_during_conn_close")
            self.closed = True
            self.db.events.append("conn_close")


class _FakeFeedbackDB:
    def __init__(self) -> None:
        self.queries: list[tuple[str, list[Any]]] = []
        self.events: list[str] = []
        self.schemas: set[str] = set()
        self.tables: set[tuple[str, str]] = set()
        self.indexes: set[tuple[str, str, str]] = set()
        self.rows: dict[str, dict[str, Any]] = {}

    def connect(self, _config: IrisVectorConfig) -> _FakeFeedbackConnection:
        self.events.append("connect")
        return _FakeFeedbackConnection(self)

    def execute_sql(self, sql: str, params: list[Any]) -> tuple[list[tuple[Any, ...]], int]:
        clean_sql = " ".join(sql.strip().split())
        self.queries.append((clean_sql, params))
        upper = clean_sql.upper()

        if "FROM INFORMATION_SCHEMA.SCHEMATA" in upper:
            return [(1 if params[0].upper() in self.schemas else 0,)], 1
        if "FROM INFORMATION_SCHEMA.TABLES" in upper:
            return [(1 if (params[0].upper(), params[1].upper()) in self.tables else 0,)], 1
        if "FROM INFORMATION_SCHEMA.INDEXES" in upper:
            key = (params[0].upper(), params[1].upper(), params[2].upper())
            return [(1 if key in self.indexes else 0,)], 1
        if upper.startswith("CREATE SCHEMA"):
            self.schemas.add(clean_sql.split()[-1].upper())
            return [], 0
        if upper.startswith("CREATE TABLE"):
            table_token = clean_sql.split("(")[0].split()[-1].upper()
            schema, table = table_token.split(".")
            self.tables.add((schema, table))
            return [], 0
        if upper.startswith("CREATE INDEX"):
            parts = clean_sql.split()
            idx_name = parts[2].upper()
            table_token = parts[5].upper()
            schema, table = table_token.split(".")
            self.indexes.add((schema, table, idx_name))
            return [], 0
        if upper.startswith("DELETE FROM JIPITI.FEEDBACKRAGCACHE WHERE PRECEDENTID = ?"):
            existed = params[0] in self.rows
            self.rows.pop(params[0], None)
            return [], 1 if existed else 0
        if upper.startswith("DELETE FROM JIPITI.FEEDBACKRAGCACHE WHERE CASEID = ?"):
            to_remove = [pid for pid, row in self.rows.items() if row["CaseID"] == params[0]]
            for pid in to_remove:
                del self.rows[pid]
            return [], len(to_remove)
        if upper.startswith("INSERT INTO JIPITI.FEEDBACKRAGCACHE"):
            vec = json.loads(params[3])
            self.rows[params[0]] = {
                "PrecedentID": params[0],
                "CaseID": params[1],
                "EventID": params[2],
                "Embedding": vec,
                "Decision": params[4],
                "AiGrade": params[5],
                "ClinicianGrade": params[6],
                "Agreed": params[7],
                "SplitTag": params[8],
                "EventSummary": params[9],
                "ClinicianComment": params[10],
                "Digest": params[11],
                "UpdatedAt": params[12],
            }
            return [], 1
        if upper.startswith("SELECT COUNT(*) FROM JIPITI.FEEDBACKRAGCACHE"):
            return [(len(self.rows),)], 1
        if "VECTOR_COSINE(EMBEDDING, TO_VECTOR(?, DOUBLE)) AS SIM" in upper:
            top_k = int(params[0])
            query_vec = json.loads(params[1])
            idx = 2
            exclude_case_id = None
            excluded_splits: set[str] = set()
            excluded_events: set[str] = set()
            if "CASEID <> ?" in upper:
                exclude_case_id = params[idx]
                idx += 1
            if "SPLITTAG NOT IN" in upper:
                split_clause = upper.split("SPLITTAG NOT IN (", 1)[1].split(")", 1)[0]
                n_splits = split_clause.count("?")
                excluded_splits = {str(p).upper() for p in params[idx : idx + n_splits]}
                idx += n_splits
            if "EVENTID NOT IN" in upper:
                event_clause = upper.split("EVENTID NOT IN (", 1)[1].split(")", 1)[0]
                n_events = event_clause.count("?")
                excluded_events = {str(p) for p in params[idx : idx + n_events]}
                idx += n_events

            scored: list[tuple[Any, ...]] = []
            for row in self.rows.values():
                if exclude_case_id and row["CaseID"] == exclude_case_id:
                    continue
                if row["SplitTag"].upper() in excluded_splits:
                    continue
                if row["EventID"] in excluded_events:
                    continue
                sim = cosine_similarity(query_vec, row["Embedding"])
                scored.append(
                    (
                        row["PrecedentID"],
                        row["CaseID"],
                        row["EventID"],
                        row["Decision"],
                        row["AiGrade"],
                        row["ClinicianGrade"],
                        row["Agreed"],
                        row["SplitTag"],
                        row["EventSummary"],
                        row["ClinicianComment"],
                        row["Digest"],
                        row["UpdatedAt"],
                        sim,
                    )
                )
            scored.sort(key=lambda item: (-item[12], item[0]))
            return scored[:top_k], len(scored[:top_k])
        if upper.startswith("SELECT TOP ? PRECEDENTID"):
            limit = int(params[0])
            items = sorted(
                self.rows.values(),
                key=lambda row: (row["UpdatedAt"], row["PrecedentID"]),
                reverse=True,
            )[:limit]
            rows = [
                (
                    row["PrecedentID"],
                    row["CaseID"],
                    row["EventID"],
                    row["Decision"],
                    row["AiGrade"],
                    row["ClinicianGrade"],
                    row["Agreed"],
                    row["SplitTag"],
                    row["EventSummary"],
                    row["ClinicianComment"],
                    row["Digest"],
                    row["UpdatedAt"],
                )
                for row in items
            ]
            return rows, len(rows)

        raise AssertionError(f"Unexpected SQL in fake DB: {clean_sql}")


class IrisFeedbackRagStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = _FakeFeedbackDB()
        self.config = IrisVectorConfig(dimension=8)
        self.store = IrisFeedbackRagStore(config=self.config, connect_factory=self.db.connect)

    def test_ensure_schema_is_idempotent_and_creates_hnsw_index(self) -> None:
        first = self.store.ensure_schema()
        self.assertEqual(
            first,
            {"schema_created": True, "table_created": True, "index_created": True},
        )
        self.assertIn(("JIPITI", "FEEDBACKRAGCACHE"), self.db.tables)
        self.assertIn(("JIPITI", "FEEDBACKRAGCACHE", "FEEDBACKRAGHNSWIDX"), self.db.indexes)
        self.assertNotIn("cursor_still_open_during_conn_close", self.db.events)

        ddl_queries = [sql for sql, _ in self.db.queries if sql.upper().startswith("CREATE ")]
        self.assertTrue(any("VECTOR(DOUBLE, 8)" in sql for sql in ddl_queries))
        self.assertTrue(
            any("AS HNSW(Distance='Cosine', M=16, efConstruction=200)" in sql for sql in ddl_queries)
        )

        second = self.store.ensure_schema()
        self.assertEqual(
            second,
            {"schema_created": False, "table_created": False, "index_created": False},
        )

    def test_upsert_search_filters_case_and_blind_split(self) -> None:
        self.store.ensure_schema()
        self.store.upsert(_make_record(case_id="CASE-DEV", split_tag="DEV"), [1.0, 0.0, 0, 0, 0, 0, 0, 0])
        self.store.upsert(_make_record(case_id="CASE-BLIND", split_tag="BLIND"), [1.0, 0.0, 0, 0, 0, 0, 0, 0])
        self.store.upsert(_make_record(case_id="CASE-OTHER", split_tag="PROD"), [0.8, 0.6, 0, 0, 0, 0, 0, 0])
        self.assertEqual(self.store.count(), 3)

        # Default exclude_splits=("BLIND",) excludes CASE-BLIND; exclude_case_id excludes CASE-DEV
        matches = self.store.search(
            [1.0, 0.0, 0, 0, 0, 0, 0, 0],
            k=5,
            exclude_case_id="CASE-DEV",
        )
        self.assertEqual([m.case_id for m in matches], ["CASE-OTHER"])
        self.assertAlmostEqual(matches[0].similarity, 0.8, places=5)

        # Without exclude_case_id, CASE-DEV ranks above CASE-OTHER, CASE-BLIND stays hidden
        matches_all_non_blind = self.store.search([1.0, 0.0, 0, 0, 0, 0, 0, 0], k=5)
        self.assertEqual([m.case_id for m in matches_all_non_blind], ["CASE-DEV", "CASE-OTHER"])

        # Explicitly allowing BLIND returns all three
        matches_with_blind = self.store.search([1.0, 0.0, 0, 0, 0, 0, 0, 0], k=5, exclude_splits=())
        self.assertEqual(len(matches_with_blind), 3)

        # Excluding specific event_ids (e.g. CASE) filters them out in SQL
        self.store.upsert(
            _make_record(case_id="CASE-ZERO", event_id="CASE", split_tag="PROD"),
            [1.0, 0.0, 0, 0, 0, 0, 0, 0],
        )
        matches_no_case_event = self.store.search(
            [1.0, 0.0, 0, 0, 0, 0, 0, 0],
            k=5,
            exclude_event_ids=("CASE",),
        )
        self.assertNotIn("CASE-ZERO", [m.case_id for m in matches_no_case_event])

    def test_lazy_schema_init_recovers_after_startup_outage(self) -> None:
        attempts = {"fail": True}

        def flaky_connect(config: IrisVectorConfig) -> _FakeFeedbackConnection:
            if attempts["fail"]:
                raise ConnectionError("IRIS SQL restarting")
            return self.db.connect(config)

        store = IrisFeedbackRagStore(config=self.config, connect_factory=flaky_connect)
        with self.assertRaises(ConnectionError):
            store.ensure_schema()
        self.assertFalse(store._schema_ensured)

        # Once IRIS becomes reachable, first operation lazily ensures schema once
        attempts["fail"] = False
        store.upsert(_make_record(case_id="CASE-RECOVER"), _unit_vec(0))
        self.assertTrue(store._schema_ensured)
        self.assertIn(("JIPITI", "FEEDBACKRAGCACHE"), self.db.tables)
        self.assertEqual(store.count(), 1)

    def test_upsert_overwrites_and_delete_case_removes_all_case_events(self) -> None:
        self.store.ensure_schema()
        self.store.upsert(
            _make_record(case_id="CASE-001", event_id="E1", clinician_grade="IIIb"),
            _unit_vec(0),
        )
        self.store.upsert(
            _make_record(case_id="CASE-001", event_id="E1", clinician_grade="IIIa", agreed=False),
            _unit_vec(0),
        )
        self.store.upsert(
            _make_record(case_id="CASE-001", event_id="E2", clinician_grade="I"),
            _unit_vec(1),
        )
        self.store.upsert(
            _make_record(case_id="CASE-002", event_id="E1", clinician_grade="II"),
            _unit_vec(2),
        )
        self.assertEqual(self.store.count(), 3)

        listed = self.store.list_all(limit=10)
        by_id = {r.precedent_id: r for r in listed}
        self.assertEqual(by_id["CASE-001:E1"].clinician_grade, "IIIa")
        self.assertFalse(by_id["CASE-001:E1"].agreed)

        deleted = self.store.delete_case("CASE-001")
        self.assertEqual(deleted, 2)
        self.assertEqual(self.store.count(), 1)

    def test_validation_rejects_bad_vector_or_k(self) -> None:
        with self.assertRaises(ValueError):
            self.store.upsert(_make_record(), [1.0, 2.0])  # wrong dim
        with self.assertRaises(ValueError):
            self.store.upsert(_make_record(), [math.nan] + [0.0] * 7)
        with self.assertRaises(ValueError):
            self.store.search(_unit_vec(0), k=0)
        with self.assertRaises(ValueError):
            self.store.list_all(limit=0)


class InMemoryFeedbackRagStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryFeedbackRagStore(dim=4)

    def test_upsert_search_exclude_and_delete(self) -> None:
        self.store.upsert(
            _make_record(case_id="C1", event_id="E1", split_tag="DEV", updated_at="2026-01-01T00:00:00Z"),
            [1.0, 0.0, 0.0, 0.0],
        )
        self.store.upsert(
            _make_record(case_id="C2", event_id="E1", split_tag="BLIND", updated_at="2026-01-02T00:00:00Z"),
            [1.0, 0.0, 0.0, 0.0],
        )
        self.store.upsert(
            _make_record(case_id="C3", event_id="E1", split_tag="PROD", updated_at="2026-01-03T00:00:00Z"),
            [0.6, 0.8, 0.0, 0.0],
        )
        self.assertEqual(self.store.count(), 3)

        matches = self.store.search([1.0, 0.0, 0.0, 0.0], k=3, exclude_case_id="C1")
        self.assertEqual([m.case_id for m in matches], ["C3"])
        self.assertAlmostEqual(matches[0].similarity, 0.6, places=5)

        listed = self.store.list_all(limit=2)
        self.assertEqual([r.case_id for r in listed], ["C3", "C2"])

        self.assertEqual(self.store.delete_case("C1"), 1)
        self.assertEqual(self.store.count(), 2)

    def test_dimension_mismatch_raises(self) -> None:
        with self.assertRaises(ValueError):
            self.store.upsert(_make_record(), [1.0, 0.0])
        with self.assertRaises(ValueError):
            self.store.search([1.0, 0.0])


if __name__ == "__main__":
    unittest.main()
