"""Tests for IRIS HNSW vector cache adapter.

Tested against stdlib unittest and pytest without requiring IRIS driver.
"""

from __future__ import annotations

import json
import os
import sys
import unittest
from collections.abc import Sequence
from typing import Any

from jipiti.models import CDGrade
from jipiti.similarity import cosine_similarity


class FakeIrisCursor:
    def __init__(self, db: FakeIrisDB) -> None:
        self.db = db
        self.closed = False
        self.last_query = ""
        self.last_params: list[Any] = []
        self._results: list[tuple[Any, ...]] = []
        self._iter_idx = 0
        self.rowcount = 0

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> None:
        if self.closed:
            raise RuntimeError("Cannot execute on closed cursor")
        self.last_query = sql
        self.last_params = list(params) if params is not None else []
        self._results, self.rowcount = self.db.execute_sql(sql, self.last_params)
        self._iter_idx = 0

    def fetchone(self) -> tuple[Any, ...] | None:
        if self.closed:
            raise RuntimeError("Cannot fetch on closed cursor")
        if self._iter_idx < len(self._results):
            row = self._results[self._iter_idx]
            self._iter_idx += 1
            return row
        return None

    def fetchall(self) -> list[tuple[Any, ...]]:
        if self.closed:
            raise RuntimeError("Cannot fetch on closed cursor")
        remaining = self._results[self._iter_idx :]
        self._iter_idx = len(self._results)
        return remaining

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.db.record_event("cursor_close")


class FakeIrisConnection:
    def __init__(self, db: FakeIrisDB) -> None:
        self.db = db
        self.autocommit = False
        self.closed = False
        self._active_cursor: FakeIrisCursor | None = None

    def cursor(self) -> FakeIrisCursor:
        if self.closed:
            raise RuntimeError("Cannot create cursor on closed connection")
        self._active_cursor = FakeIrisCursor(self.db)
        self.db.record_event("cursor_open")
        return self._active_cursor

    def close(self) -> None:
        if not self.closed:
            if self._active_cursor is not None and not self._active_cursor.closed:
                self.db.record_event("cursor_still_open_during_conn_close")
            self.closed = True
            self.db.record_event("conn_close")


class FakeIrisDB:
    def __init__(self) -> None:
        self.queries: list[tuple[str, list[Any]]] = []
        self.events: list[str] = []
        self.schemas: set[str] = set()
        self.tables: set[tuple[str, str]] = set()
        self.indexes: set[tuple[str, str, str]] = set()
        self.records: dict[str, dict[str, Any]] = {}

    def connect(self, config: Any) -> FakeIrisConnection:
        self.record_event("connect")
        return FakeIrisConnection(self)

    def record_event(self, event: str) -> None:
        self.events.append(event)

    def execute_sql(self, sql: str, params: list[Any]) -> tuple[list[tuple[Any, ...]], int]:
        clean_sql = " ".join(sql.strip().split())
        self.queries.append((clean_sql, params))
        upper_sql = clean_sql.upper()

        if "FROM INFORMATION_SCHEMA.SCHEMATA" in upper_sql:
            schema_arg = params[0].upper() if params else ""
            count = 1 if schema_arg in self.schemas else 0
            return [(count,)], 1

        if "FROM INFORMATION_SCHEMA.TABLES" in upper_sql:
            schema_arg = params[0].upper()
            table_arg = params[1].upper()
            count = 1 if (schema_arg, table_arg) in self.tables else 0
            return [(count,)], 1

        if "FROM INFORMATION_SCHEMA.INDEXES" in upper_sql:
            schema_arg = params[0].upper()
            table_arg = params[1].upper()
            idx_arg = params[2].upper()
            count = 1 if (schema_arg, table_arg, idx_arg) in self.indexes else 0
            return [(count,)], 1

        if upper_sql.startswith("CREATE SCHEMA"):
            parts = clean_sql.split()
            schema_name = parts[-1].upper()
            self.schemas.add(schema_name)
            return [], 0

        if upper_sql.startswith("CREATE TABLE"):
            # Table is Jipiti.VectorCache
            self.tables.add(("JIPITI", "VECTORCACHE"))
            return [], 0

        if upper_sql.startswith("CREATE INDEX"):
            self.indexes.add(("JIPITI", "VECTORCACHE", "VECTORHNSWIDX"))
            return [], 0

        if upper_sql.startswith("DELETE FROM JIPITI.VECTORCACHE WHERE CASEID = ?"):
            cid = params[0]
            existed = cid in self.records
            if existed:
                del self.records[cid]
            return [], 1 if existed else 0

        if upper_sql.startswith("INSERT INTO JIPITI.VECTORCACHE"):
            # params: [case_id, vec_str, grade, cci, digest, updated_at]
            cid, vec_str, grade, cci, digest, updated_at = params
            vec = json.loads(vec_str)
            self.records[cid] = {
                "CaseID": cid,
                "Embedding": vec,
                "Grade": grade,
                "CCIScore": float(cci),
                "Digest": digest,
                "UpdatedAt": updated_at,
            }
            return [], 1

        if upper_sql.startswith("UPDATE JIPITI.VECTORCACHE"):
            grade, cci, updated_at, cid = params
            if cid in self.records:
                self.records[cid]["Grade"] = grade
                self.records[cid]["CCIScore"] = float(cci)
                self.records[cid]["UpdatedAt"] = updated_at
            return [], 1

        if upper_sql.startswith("SELECT COUNT(*) FROM JIPITI.VECTORCACHE"):
            return [(len(self.records),)], 1

        if "FROM JIPITI.VECTORCACHE C," in upper_sql or "FROM JIPITI.VECTORCACHE C JOIN" in upper_sql:
            # Nearest query with self-join: params = [k, case_id, case_id]
            k = int(params[0])
            src_case_id = str(params[1])
            src_row = self.records.get(src_case_id)
            if not src_row:
                return [], 0
            src_vec = src_row["Embedding"]

            scored = []
            for cid, row in self.records.items():
                if cid == src_case_id:
                    continue
                score = cosine_similarity(src_vec, row["Embedding"])
                scored.append((cid, row["Grade"], row["CCIScore"], row["Digest"], row["UpdatedAt"], score))
            scored.sort(key=lambda item: item[5], reverse=True)
            return scored[:k], len(scored[:k])

        if upper_sql.startswith("SELECT TOP ?") and "TO_VECTOR(?, DOUBLE)" in upper_sql:
            # Search query: params = [k, vec_str]
            k = int(params[0])
            q_vec = json.loads(params[1])
            scored = []
            for cid, row in self.records.items():
                score = cosine_similarity(q_vec, row["Embedding"])
                scored.append((cid, row["Grade"], row["CCIScore"], row["Digest"], row["UpdatedAt"], score))
            scored.sort(key=lambda item: item[5], reverse=True)
            return scored[:k], len(scored[:k])

        return [], 0


# Late-imported under test to verify import structure
from jipiti.vector_store import (
    IrisVectorCache,
    IrisVectorConfig,
    IrisVectorStore,
    VectorMatch,
    format_vector_param,
)


class TestIrisVectorConfig(unittest.TestCase):
    def test_default_config_matches_requirements(self):
        cfg = IrisVectorConfig()
        self.assertEqual(cfg.host, "iris-fhir")
        self.assertEqual(cfg.port, 1972)
        self.assertEqual(cfg.namespace, "FHIRSERVER")
        self.assertEqual(cfg.dimension, 384)
        self.assertEqual(cfg.username, "SuperUser")
        self.assertIsNotNone(cfg.password)

    def test_as_connect_kwargs_keys(self):
        cfg = IrisVectorConfig(
            host="custom-host",
            port=1980,
            namespace="USER",
            username="test_user",
            password="secret_password",
        )
        kwargs = cfg.as_connect_kwargs()
        self.assertEqual(
            kwargs,
            {
                "hostname": "custom-host",
                "port": 1980,
                "namespace": "USER",
                "username": "test_user",
                "password": "secret_password",
            },
        )

    def test_from_env_loading(self):
        old_env = os.environ.copy()
        try:
            os.environ["IRIS_HOST"] = "remote-iris"
            os.environ["IRIS_PORT"] = "1973"
            os.environ["IRIS_NAMESPACE"] = "DEVFHIR"
            os.environ["IRIS_USERNAME"] = "devuser"
            os.environ["IRIS_PASSWORD"] = "devpass"
            os.environ["IRIS_VECTOR_DIM"] = "384"

            cfg = IrisVectorConfig.from_env()
            self.assertEqual(cfg.host, "remote-iris")
            self.assertEqual(cfg.port, 1973)
            self.assertEqual(cfg.namespace, "DEVFHIR")
            self.assertEqual(cfg.username, "devuser")
            self.assertEqual(cfg.password, "devpass")
            self.assertEqual(cfg.dimension, 384)
        finally:
            os.environ.clear()
            os.environ.update(old_env)


class TestLazyDriverImport(unittest.TestCase):
    def test_lazy_import_iris_raises_informative_error_when_missing(self):
        import builtins

        old_iris = sys.modules.pop("iris", None)
        real_import = builtins.__import__
        try:
            store = IrisVectorStore(connect_factory=None)

            def failing_import(name, *args, **kwargs):
                if name == "iris":
                    raise ImportError("No module named 'iris'")
                return real_import(name, *args, **kwargs)

            builtins.__import__ = failing_import  # ty: ignore[invalid-assignment]
            with self.assertRaises(ImportError) as ctx, store.connection():
                pass
            self.assertIn("iris driver is required", str(ctx.exception))
        finally:
            builtins.__import__ = real_import
            if old_iris is not None:
                sys.modules["iris"] = old_iris


class TestConnectionLifecycleAndAutocommit(unittest.TestCase):
    def setUp(self):
        self.db = FakeIrisDB()
        self.store = IrisVectorStore(connect_factory=self.db.connect)

    def test_context_manager_sets_autocommit_and_closes_cursor_before_conn(self):
        with self.store.connection() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM INFORMATION_SCHEMA.TABLES WHERE UPPER(TABLE_SCHEMA) = ? AND UPPER(TABLE_NAME) = ?",
                ["JIPITI", "VECTORCACHE"],
            )
            _ = cursor.fetchone()

        self.assertIn("cursor_open", self.db.events)
        self.assertIn("cursor_close", self.db.events)
        self.assertIn("conn_close", self.db.events)
        self.assertNotIn("cursor_still_open_during_conn_close", self.db.events)

        c_close_idx = self.db.events.index("cursor_close")
        conn_close_idx = self.db.events.index("conn_close")
        self.assertLess(c_close_idx, conn_close_idx, "Cursor must close before connection")

    def test_teardown_happens_on_exception(self):
        with self.assertRaises(RuntimeError), self.store.connection():
            raise RuntimeError("Operation failure")

        self.assertIn("cursor_close", self.db.events)
        self.assertIn("conn_close", self.db.events)
        self.assertNotIn("cursor_still_open_during_conn_close", self.db.events)


class TestEnsureSchemaIdempotence(unittest.TestCase):
    def setUp(self):
        self.db = FakeIrisDB()
        self.store = IrisVectorStore(connect_factory=self.db.connect)

    def test_ensure_schema_creates_schema_table_and_hnsw_index(self):
        res1 = self.store.ensure_schema()
        self.assertTrue(res1["table_created"])
        self.assertTrue(res1["index_created"])

        # Check queries executed
        executed_sqls = [q[0].upper() for q in self.db.queries]
        self.assertTrue(any("CREATE TABLE JIPITI.VECTORCACHE" in q for q in executed_sqls))
        self.assertTrue(
            any(
                "CREATE INDEX VECTORHNSWIDX ON TABLE JIPITI.VECTORCACHE (EMBEDDING) AS HNSW(DISTANCE='COSINE', M=16, EFCONSTRUCTION=200)"
                in q
                for q in executed_sqls
            )
        )

        # Second call should detect existing table and index
        self.db.queries.clear()
        res2 = self.store.ensure_schema()
        self.assertFalse(res2["table_created"])
        self.assertFalse(res2["index_created"])
        executed_sqls2 = [q[0].upper() for q in self.db.queries]
        self.assertFalse(any(q.startswith("CREATE TABLE") for q in executed_sqls2))
        self.assertFalse(any(q.startswith("CREATE INDEX") for q in executed_sqls2))


class TestVectorFormattingAndValidation(unittest.TestCase):
    def test_format_vector_param_valid(self):
        vec = [0.1] * 384
        out = format_vector_param(vec, expected_dim=384)
        self.assertTrue(out.startswith("[0.1,"))
        self.assertTrue(out.endswith("]"))
        parsed = json.loads(out)
        self.assertEqual(len(parsed), 384)
        self.assertAlmostEqual(parsed[0], 0.1)

    def test_format_vector_param_dimension_mismatch(self):
        with self.assertRaises(ValueError) as ctx:
            format_vector_param([0.1] * 10, expected_dim=384)
        self.assertIn("384-dim", str(ctx.exception))

    def test_format_vector_param_non_finite_rejected(self):
        vec_nan = [0.1] * 383 + [float("nan")]
        with self.assertRaises(ValueError) as ctx:
            format_vector_param(vec_nan, expected_dim=384)
        self.assertIn("non-finite", str(ctx.exception).lower())

        vec_inf = [0.1] * 383 + [float("inf")]
        with self.assertRaises(ValueError) as ctx:
            format_vector_param(vec_inf, expected_dim=384)
        self.assertIn("non-finite", str(ctx.exception).lower())


class TestUpsertValidationAndContract(unittest.TestCase):
    def setUp(self):
        self.db = FakeIrisDB()
        self.store = IrisVectorStore(connect_factory=self.db.connect)

    def test_case_id_validation(self):
        unit_vec = [1.0] + [0.0] * 383
        with self.assertRaises(ValueError):
            self.store.upsert("", unit_vec)
        with self.assertRaises(ValueError):
            self.store.upsert("   ", unit_vec)
        with self.assertRaises(ValueError):
            self.store.upsert("A" * 65, unit_vec)

    def test_digest_max_length_validated(self):
        unit_vec = [1.0] + [0.0] * 383
        valid_digest = "A" * 4000
        self.store.upsert("CASE-10", unit_vec, digest=valid_digest)

        invalid_digest = "A" * 4001
        with self.assertRaises(ValueError) as ctx:
            self.store.upsert("CASE-11", unit_vec, digest=invalid_digest)
        self.assertIn("4000", str(ctx.exception))

    def test_grade_and_cci_validation(self):
        unit_vec = [1.0] + [0.0] * 383
        # Accepts CDGrade enum
        self.store.upsert("CASE-01", unit_vec, grade=CDGrade.IIIA, cci=26.2)
        rec = self.db.records["CASE-01"]
        self.assertEqual(rec["Grade"], "IIIa")
        self.assertEqual(rec["CCIScore"], 26.2)

        # Grade too long
        with self.assertRaises(ValueError):
            self.store.upsert("CASE-02", unit_vec, grade="GRADE_TOO_LONG")

        # Non-finite cci
        with self.assertRaises(ValueError):
            self.store.upsert("CASE-03", unit_vec, cci=float("nan"))

    def test_upsert_sql_contract(self):
        self.db.queries.clear()
        unit_vec = [1.0] + [0.0] * 383
        self.store.upsert("CASE-SQL", unit_vec, grade="II", cci=12.5, digest="Short clinical digest")

        sqls = [q[0].upper() for q in self.db.queries]
        self.assertTrue(any("DELETE FROM JIPITI.VECTORCACHE WHERE CASEID = ?" in q for q in sqls))
        self.assertTrue(
            any("INSERT INTO JIPITI.VECTORCACHE" in q and "TO_VECTOR(?, DOUBLE)" in q for q in sqls)
        )


class TestSearchAndNearest(unittest.TestCase):
    def setUp(self):
        self.db = FakeIrisDB()
        self.store = IrisVectorStore(connect_factory=self.db.connect)
        self.store.ensure_schema()

        # Insert 3 orthogonal-ish cases
        v1 = [1.0] + [0.0] * 383
        v2 = [0.8, 0.6] + [0.0] * 382
        v3 = [0.0, 1.0] + [0.0] * 382

        self.store.upsert("C-01", v1, grade="I", cci=5.0, digest="Case 1")
        self.store.upsert("C-02", v2, grade="II", cci=15.0, digest="Case 2")
        self.store.upsert("C-03", v3, grade="IIIb", cci=35.0, digest="Case 3")

    def test_k_validation_limits(self):
        v = [1.0] + [0.0] * 383
        with self.assertRaises(ValueError):
            self.store.search(v, k=0)
        with self.assertRaises(ValueError):
            self.store.search(v, k=51)
        with self.assertRaises(ValueError):
            self.store.search(v, k=-1)
        with self.assertRaises(ValueError):
            self.store.nearest("C-01", k=0)
        with self.assertRaises(ValueError):
            self.store.nearest("C-01", k=55)

    def test_search_orders_by_similarity_desc(self):
        # Query close to C-01
        q_vec = [1.0] + [0.0] * 383
        matches = self.store.search(q_vec, k=3)

        self.assertEqual(len(matches), 3)
        self.assertEqual(matches[0].case_id, "C-01")
        self.assertEqual(matches[1].case_id, "C-02")
        self.assertEqual(matches[2].case_id, "C-03")
        self.assertAlmostEqual(matches[0].score, 1.0, places=4)
        self.assertAlmostEqual(matches[1].score, 0.8, places=4)
        self.assertAlmostEqual(matches[2].score, 0.0, places=4)

        # Check VectorMatch compatibility properties
        m = matches[0]
        self.assertEqual(m.item_id, "C-01")
        self.assertEqual(m.cci_score, 5.0)
        self.assertEqual(m.grade, "I")
        self.assertEqual(m.digest, "Case 1")
        self.assertIn("grade", m.metadata)

    def test_nearest_excludes_source_case(self):
        self.db.queries.clear()
        matches = self.store.nearest("C-01", k=2)

        # C-01 must be excluded
        matched_ids = [m.case_id for m in matches]
        self.assertNotIn("C-01", matched_ids)
        self.assertEqual(matched_ids, ["C-02", "C-03"])
        self.assertAlmostEqual(matches[0].score, 0.8, places=4)

        # Verify SQL contract uses novel self join
        clean_sqls = [q[0].upper() for q in self.db.queries]
        nearest_sql = next(
            q
            for q in clean_sqls
            if "FROM JIPITI.VECTORCACHE C," in q or "FROM JIPITI.VECTORCACHE C JOIN" in q
        )
        self.assertIn("SELECT TOP ?", nearest_sql)
        self.assertIn("C.CASEID <> ?", nearest_sql)
        self.assertIn("VECTOR_COSINE(C.EMBEDDING, Q.EMBEDDING)", nearest_sql)

    def test_count_and_delete(self):
        self.assertEqual(self.store.count(), 3)
        deleted = self.store.delete("C-02")
        self.assertTrue(deleted)
        self.assertEqual(self.store.count(), 2)

        # Nearest to C-01 should now only find C-03
        matches = self.store.nearest("C-01", k=5)
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].case_id, "C-03")

    def test_signoff_metadata_update_preserves_vector(self):
        before = list(self.db.records["C-02"]["Embedding"])
        self.store.update_metadata("C-02", "IIIa", 26.2)

        record = self.db.records["C-02"]
        self.assertEqual(record["Grade"], "IIIa")
        self.assertEqual(record["CCIScore"], 26.2)
        self.assertEqual(record["Embedding"], before)
        self.assertTrue(any(q[0].upper().startswith("UPDATE JIPITI.VECTORCACHE") for q in self.db.queries))


class TestAliasIrisVectorCache(unittest.TestCase):
    def test_iris_vector_cache_is_alias(self):
        self.assertIs(IrisVectorCache, IrisVectorStore)

    def test_satisfies_vector_sink_protocol(self):
        from jipiti.vector_index import VectorSink

        store = IrisVectorStore()
        self.assertIsInstance(store, VectorSink)

    def test_vector_match_dict_access_and_aliases(self):
        match = VectorMatch(
            case_id="CASE-100",
            score=0.95,
            grade="IIIb",
            cci=33.7,
            digest="Patient underwent relaparotomy.",
            updated_at="2024-01-01T00:00:00Z",
        )
        self.assertEqual(match.similarity, 0.95)
        self.assertEqual(match["case_id"], "CASE-100")
        self.assertEqual(match["similarity"], 0.95)
        self.assertEqual(match["grade"], "IIIb")
        self.assertEqual(match["cci"], 33.7)
        self.assertEqual(match["digest"], "Patient underwent relaparotomy.")
        self.assertEqual(match["updated_at"], "2024-01-01T00:00:00Z")
        self.assertEqual(match.to_dict()["similarity"], 0.95)
        with self.assertRaises(KeyError):
            _ = match["unknown_key"]


if __name__ == "__main__":
    unittest.main()
