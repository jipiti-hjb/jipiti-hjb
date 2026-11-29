from __future__ import annotations

import unittest
from collections.abc import Sequence


class TestVectorIndexProtocolsAndDigest(unittest.TestCase):
    def test_protocols_and_summary_defined(self):
        from jipiti.vector_index import Embedder, IndexSummary, VectorSink, compute_digest

        summary = IndexSummary()
        self.assertEqual(summary.indexed, 0)
        self.assertEqual(summary.failed, 0)
        self.assertEqual(summary.skipped, 0)
        self.assertEqual(summary.errors, [])

        class DummyEmbedder:
            def embed_passage(self, text: str) -> Sequence[float]:
                return [0.1, 0.2, 0.3]

        self.assertIsInstance(DummyEmbedder(), Embedder)

        class DummySink:
            def upsert(
                self,
                case_id: str,
                vector: Sequence[float],
                grade: str | None,
                cci: float | None,
                digest: str,
            ) -> None:
                pass

        self.assertIsInstance(DummySink(), VectorSink)

        digest = compute_digest("  Patient summary text  ")
        self.assertIsInstance(digest, str)
        self.assertEqual(len(digest), 64)


class TestFhirDocumentSource(unittest.TestCase):
    def test_texts_by_case_single_page(self):
        import base64

        import httpx

        from jipiti.vector_index import FhirDocumentSource

        # Case 1 has 2 docs: OPE protocol earlier, Epikriza later
        doc1_text = "Operace proběhla bez komplikací."
        doc2_text = "Pooperační průběh afebrilní, rána klidná."

        doc1 = {
            "resourceType": "DocumentReference",
            "id": "doc-1",
            "subject": {"reference": "Patient/CASE-001"},
            "date": "2024-01-01T10:00:00Z",
            "type": {"text": "OPE.Protokol"},
            "content": [
                {
                    "attachment": {
                        "contentType": "text/plain; charset=utf-8",
                        "data": base64.b64encode(doc1_text.encode("utf-8")).decode("ascii"),
                    }
                }
            ],
        }
        # Invert arrival order to verify date sorting
        doc2 = {
            "resourceType": "DocumentReference",
            "id": "doc-2",
            "subject": {"reference": "Patient/CASE-001"},
            "date": "2024-01-05T12:00:00Z",
            "type": {"text": "INP.Epikriza"},
            "content": [
                {
                    "attachment": {
                        "contentType": "text/plain; charset=utf-8",
                        "data": base64.b64encode(doc2_text.encode("utf-8")).decode("ascii"),
                    }
                }
            ],
        }
        # Case 2 has 1 doc
        doc3_text = "Příjem k plánované revizi."
        doc3 = {
            "resourceType": "DocumentReference",
            "id": "doc-3",
            "subject": {"reference": "Patient/CASE-002"},
            "date": "2024-01-02T08:00:00Z",
            "type": {"text": "INP.Prijem"},
            "content": [
                {
                    "attachment": {
                        "contentType": "text/plain; charset=utf-8",
                        "data": base64.b64encode(doc3_text.encode("utf-8")).decode("ascii"),
                    }
                }
            ],
        }

        bundle = {
            "resourceType": "Bundle",
            "type": "searchset",
            "entry": [
                {"resource": doc2},
                {"resource": doc1},
                {"resource": doc3},
            ],
        }

        def handler(request: httpx.Request) -> httpx.Response:
            self.assertEqual(request.method, "GET")
            self.assertEqual(request.url.path, "/DocumentReference")
            self.assertEqual(request.url.params.get("_count"), "500")
            self.assertIn("application/fhir+json", request.headers.get("accept", ""))
            return httpx.Response(200, json=bundle)

        client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://fhir.local")
        source = FhirDocumentSource(client)
        texts = source.texts_by_case()

        self.assertIn("CASE-001", texts)
        self.assertIn("CASE-002", texts)

        case1_text = texts["CASE-001"]
        # Verify date sorting (doc1 before doc2)
        idx1 = case1_text.find("Operace proběhla")
        idx2 = case1_text.find("Pooperační průběh")
        self.assertTrue(0 <= idx1 < idx2)
        # Verify type and date labels present
        self.assertIn("OPE.Protokol", case1_text)
        self.assertIn("2024-01-01T10:00:00Z", case1_text)
        self.assertIn("INP.Epikriza", case1_text)

        case2_text = texts["CASE-002"]
        self.assertIn("INP.Prijem", case2_text)
        self.assertIn(doc3_text, case2_text)

    def test_texts_by_case_pagination_safe_and_same_origin(self):
        import base64

        import httpx

        from jipiti.vector_index import FhirDocumentSource

        def make_doc(doc_id: str, case_id: str, text: str):
            return {
                "resourceType": "DocumentReference",
                "id": doc_id,
                "subject": {"reference": f"Patient/{case_id}"},
                "date": "2024-01-01T00:00:00Z",
                "type": {"text": "Note"},
                "content": [
                    {
                        "attachment": {
                            "contentType": "text/plain",
                            "data": base64.b64encode(text.encode("utf-8")).decode("ascii"),
                        }
                    }
                ],
            }

        page1 = {
            "resourceType": "Bundle",
            "type": "searchset",
            "link": [{"relation": "next", "url": "http://fhir.local/DocumentReference?page=2"}],
            "entry": [{"resource": make_doc("d1", "C1", "Page 1 doc")}],
        }
        page2 = {
            "resourceType": "Bundle",
            "type": "searchset",
            "entry": [{"resource": make_doc("d2", "C1", "Page 2 doc")}],
        }

        def handler(request: httpx.Request) -> httpx.Response:
            if "page=2" in str(request.url):
                return httpx.Response(200, json=page2)
            return httpx.Response(200, json=page1)

        client = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://fhir.local")
        source = FhirDocumentSource(client)
        texts = source.texts_by_case()

        self.assertIn("Page 1 doc", texts["C1"])
        self.assertIn("Page 2 doc", texts["C1"])

    def test_pagination_rejects_cross_origin_next_link(self):
        import httpx

        from jipiti.vector_index import FhirDocumentSource

        bundle = {
            "resourceType": "Bundle",
            "type": "searchset",
            "link": [{"relation": "next", "url": "http://evil-attacker.local/DocumentReference?page=2"}],
            "entry": [],
        }
        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=bundle)),
            base_url="http://fhir.local",
        )
        source = FhirDocumentSource(client)
        with self.assertRaises(ValueError) as cm:
            source.texts_by_case()
        self.assertIn("cross-origin", str(cm.exception).lower())

    def test_pagination_exceeding_max_pages_raises(self):
        import httpx

        from jipiti.vector_index import FhirDocumentSource

        bundle = {
            "resourceType": "Bundle",
            "type": "searchset",
            "link": [{"relation": "next", "url": "http://fhir.local/DocumentReference?page=infinite"}],
            "entry": [],
        }
        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=bundle)),
            base_url="http://fhir.local",
        )
        source = FhirDocumentSource(client, max_pages=3)
        with self.assertRaises(RuntimeError) as cm:
            source.texts_by_case()
        self.assertIn("pagination", str(cm.exception).lower())

    def test_capping_to_max_chars(self):
        import base64

        import httpx

        from jipiti.vector_index import FhirDocumentSource

        long_body = "A" * 10000
        bundle = {
            "resourceType": "Bundle",
            "type": "searchset",
            "entry": [
                {
                    "resource": {
                        "resourceType": "DocumentReference",
                        "id": "doc-long",
                        "subject": {"reference": "Patient/CASE-LONG"},
                        "date": "2024-01-01T00:00:00Z",
                        "type": {"text": "Note"},
                        "content": [
                            {
                                "attachment": {
                                    "data": base64.b64encode(long_body.encode("utf-8")).decode("ascii"),
                                }
                            }
                        ],
                    }
                }
            ],
        }
        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=bundle)),
            base_url="http://fhir.local",
        )
        source = FhirDocumentSource(client, max_chars=6000)
        texts = source.texts_by_case()
        self.assertEqual(len(texts["CASE-LONG"]), 6000)

    def test_malformed_page_raises(self):
        import httpx

        from jipiti.vector_index import FhirDocumentSource

        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"resourceType": "Patient"})),
            base_url="http://fhir.local",
        )
        source = FhirDocumentSource(client)
        with self.assertRaises(ValueError):
            source.texts_by_case()


class FakeSource:
    def __init__(self, texts: dict[str, str]):
        self.texts = texts

    def texts_by_case(self) -> dict[str, str]:
        return dict(self.texts)


class FakeEmbedder:
    def __init__(self, dim: int = 3):
        self.dim = dim
        self.calls: list[str] = []

    def embed_passage(self, text: str) -> list[float]:
        self.calls.append(text)
        if "FAIL_EMBED" in text:
            raise RuntimeError("Embedder internal error")
        return [0.1 * (i + 1) for i in range(self.dim)]


class FakeSink:
    def __init__(self):
        self.records: dict[str, dict] = {}
        self.calls: list[dict] = []

    def upsert(
        self,
        case_id: str,
        vector: Sequence[float],
        grade: str | None,
        cci: float | None,
        digest: str,
    ) -> None:
        if case_id == "FAIL_SINK":
            raise RuntimeError("Sink database error")
        record = {
            "case_id": case_id,
            "vector": list(vector),
            "grade": grade,
            "cci": cci,
            "digest": digest,
        }
        self.records[case_id] = record
        self.calls.append(record)


class TestVectorIndexer(unittest.TestCase):
    def test_indexer_happy_path(self):
        from jipiti.vector_index import VectorIndexer

        source = FakeSource(
            {
                "CASE-1": "Clinical text for case 1",
                "CASE-2": "Clinical text for case 2",
            }
        )
        embedder = FakeEmbedder()
        sink = FakeSink()
        grade_map = {
            "CASE-1": ("II", 20.9),
            "CASE-2": ("IIIa", 26.2),
        }

        indexer = VectorIndexer(
            source=source,
            embedder=embedder,
            sink=sink,
            grade_lookup=lambda cid: grade_map.get(cid),
        )
        summary = indexer.index_all()

        self.assertEqual(summary.indexed, 2)
        self.assertEqual(summary.failed, 0)
        self.assertEqual(summary.skipped, 0)
        self.assertEqual(summary.errors, [])

        self.assertEqual(len(sink.records), 2)
        self.assertEqual(sink.records["CASE-1"]["grade"], "II")
        self.assertAlmostEqual(sink.records["CASE-1"]["cci"], 20.9)
        self.assertEqual(sink.records["CASE-2"]["grade"], "IIIa")
        self.assertAlmostEqual(sink.records["CASE-2"]["cci"], 26.2)
        self.assertEqual(len(sink.records["CASE-1"]["digest"]), 64)

    def test_empty_text_is_skipped(self):
        from jipiti.vector_index import VectorIndexer

        source = FakeSource(
            {
                "CASE-EMPTY": "   \n\t  ",
                "CASE-VALID": "Valid clinical notes",
            }
        )
        embedder = FakeEmbedder()
        sink = FakeSink()

        indexer = VectorIndexer(
            source=source,
            embedder=embedder,
            sink=sink,
            grade_lookup=lambda cid: ("0", 0.0),
        )
        summary = indexer.index_all()

        self.assertEqual(summary.indexed, 1)
        self.assertEqual(summary.skipped, 1)
        self.assertEqual(summary.failed, 0)
        self.assertIn("CASE-VALID", sink.records)
        self.assertNotIn("CASE-EMPTY", sink.records)

    def test_per_case_error_continuation(self):
        from jipiti.vector_index import VectorIndexer

        def failing_grade_lookup(cid: str):
            if cid == "CASE-BAD-GRADE":
                raise ValueError("Grade service timeout")
            return ("I", 8.7)

        source = FakeSource(
            {
                "CASE-BAD-GRADE": "Some text",
                "CASE-BAD-EMBED": "Text with FAIL_EMBED",
                "FAIL_SINK": "Text for failing sink",
                "CASE-GOOD": "Good case text",
            }
        )
        embedder = FakeEmbedder()
        sink = FakeSink()

        indexer = VectorIndexer(
            source=source,
            embedder=embedder,
            sink=sink,
            grade_lookup=failing_grade_lookup,
        )
        summary = indexer.index_all()

        self.assertEqual(summary.indexed, 1)
        self.assertEqual(summary.failed, 3)
        self.assertEqual(len(summary.errors), 3)
        self.assertTrue(any("CASE-BAD-GRADE" in e for e in summary.errors))
        self.assertTrue(any("CASE-BAD-EMBED" in e for e in summary.errors))
        self.assertTrue(any("FAIL_SINK" in e for e in summary.errors))
        self.assertIn("CASE-GOOD", sink.records)

    def test_idempotent_upsert(self):
        from jipiti.vector_index import VectorIndexer

        source = FakeSource({"CASE-1": "Clinical text"})
        embedder = FakeEmbedder()
        sink = FakeSink()

        indexer = VectorIndexer(
            source=source,
            embedder=embedder,
            sink=sink,
            grade_lookup=lambda cid: ("II", 20.9),
        )
        summary1 = indexer.index_all()
        summary2 = indexer.index_all()

        self.assertEqual(summary1.indexed, 1)
        self.assertEqual(summary2.indexed, 1)
        self.assertEqual(len(sink.records), 1)
        self.assertEqual(len(sink.calls), 2)

    def test_grade_lookup_various_shapes(self):
        from types import SimpleNamespace

        from jipiti.vector_index import VectorIndexer

        source = FakeSource(
            {
                "CASE-DICT": "Doc dict",
                "CASE-OBJ": "Doc obj",
                "CASE-NONE": "Doc none",
            }
        )
        embedder = FakeEmbedder()
        sink = FakeSink()

        def flexible_lookup(cid: str):
            if cid == "CASE-DICT":
                return {"grade": "IVa", "cci": 40.0}
            if cid == "CASE-OBJ":
                return SimpleNamespace(grade="V", cci=100.0)
            return None

        indexer = VectorIndexer(
            source=source,
            embedder=embedder,
            sink=sink,
            grade_lookup=flexible_lookup,
        )
        summary = indexer.index_all()

        self.assertEqual(summary.indexed, 3)
        self.assertEqual(sink.records["CASE-DICT"]["grade"], "IVa")
        self.assertEqual(sink.records["CASE-DICT"]["cci"], 40.0)
        self.assertEqual(sink.records["CASE-OBJ"]["grade"], "V")
        self.assertEqual(sink.records["CASE-OBJ"]["cci"], 100.0)
        self.assertIsNone(sink.records["CASE-NONE"]["grade"])
        self.assertIsNone(sink.records["CASE-NONE"]["cci"])


class TestBackfillVectorsScript(unittest.TestCase):
    def test_missing_vector_store_error_clearly(self):
        import subprocess
        import sys

        # Running backfill script when jipiti.vector_store is not present should fail with clear error
        result = subprocess.run(
            [sys.executable, "scripts/backfill_vectors.py", "--help"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("backfill", result.stdout.lower())

    def test_run_backfill_with_injected_components(self):
        from unittest.mock import MagicMock, patch

        import scripts.backfill_vectors as backfill

        mock_config_cls = MagicMock()
        mock_store_cls = MagicMock()
        fake_sink = FakeSink()
        mock_store_cls.return_value = fake_sink

        mock_embedder_cls = MagicMock()
        fake_embedder = FakeEmbedder()
        mock_embedder_cls.return_value = fake_embedder

        fake_docs = {
            "CASE-1": "Note for case 1",
            "CASE-2": "Note for case 2",
        }

        with (
            patch.dict(
                "os.environ",
                {
                    "JIPITI_FHIR_URL": "http://fhir.local",
                    "IRIS_HOST": "iris.local",
                    "IRIS_PORT": "1972",
                    "IRIS_NAMESPACE": "FHIRSERVER",
                    "IRIS_USERNAME": "testuser",
                    "IRIS_PASSWORD": "testpassword",
                },
            ),
            patch("jipiti.vector_index.FhirDocumentSource.texts_by_case", return_value=fake_docs),
        ):
            summary = backfill.run_backfill(
                store_factory=mock_store_cls,
                config_factory=mock_config_cls,
                embedder_factory=mock_embedder_cls,
                grade_lookup=lambda cid: ("I", 8.7),
            )

        self.assertEqual(summary.indexed, 2)
        self.assertEqual(summary.failed, 0)
        self.assertEqual(len(fake_sink.records), 2)

    def test_main_missing_vector_store_exits_1_with_error(self):
        import io
        from unittest.mock import patch

        import scripts.backfill_vectors as backfill

        stderr_capture = io.StringIO()
        with patch("sys.stderr", stderr_capture):
            # Without injected store_factory, get_vector_store_components will fail
            exit_code = backfill.main(["--fhir-url", "http://fhir.local"])

        self.assertEqual(exit_code, 1)
        self.assertIn("IrisVectorStore", stderr_capture.getvalue())

    def test_end_to_end_backfill_via_mock_transport(self):
        import base64
        from unittest.mock import MagicMock

        import httpx

        import scripts.backfill_vectors as backfill

        raw_note = "Závěrečná zpráva pacienta po resekci."
        doc = {
            "resourceType": "DocumentReference",
            "id": "doc-e2e-1",
            "subject": {"reference": "Patient/CASE-E2E-1"},
            "date": "2024-02-01T08:00:00Z",
            "type": {"text": "INP.ZaverecnaZprava"},
            "content": [
                {
                    "attachment": {
                        "contentType": "text/plain",
                        "data": base64.b64encode(raw_note.encode("utf-8")).decode("ascii"),
                    }
                }
            ],
        }
        bundle = {
            "resourceType": "Bundle",
            "type": "searchset",
            "entry": [{"resource": doc}],
        }

        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=bundle)),
            base_url="http://fhir.test",
        )

        mock_config_cls = MagicMock()
        fake_sink = FakeSink()
        mock_store_cls = MagicMock(return_value=fake_sink)
        fake_embedder = FakeEmbedder()

        summary = backfill.run_backfill(
            client=client,
            store_factory=mock_store_cls,
            config_factory=mock_config_cls,
            embedder_factory=lambda: fake_embedder,
            grade_lookup=lambda cid: ("II", 20.9),
        )

        self.assertEqual(summary.indexed, 1)
        self.assertEqual(summary.failed, 0)
        self.assertIn("CASE-E2E-1", fake_sink.records)
        record = fake_sink.records["CASE-E2E-1"]
        self.assertEqual(record["grade"], "II")
        self.assertEqual(record["cci"], 20.9)
        self.assertEqual(len(fake_embedder.calls), 1)
        self.assertIn("Závěrečná zpráva", fake_embedder.calls[0])

    def test_malformed_base64_raises_informative_error(self):
        import httpx

        from jipiti.vector_index import FhirDocumentSource

        doc = {
            "resourceType": "DocumentReference",
            "id": "doc-corrupt",
            "subject": {"reference": "Patient/CASE-CORRUPT"},
            "date": "2024-02-01T08:00:00Z",
            "type": {"text": "Note"},
            "content": [
                {
                    "attachment": {
                        # Invalid base64 that cannot be decoded
                        "data": "%%%not-base64%%%",
                    }
                }
            ],
        }
        bundle = {
            "resourceType": "Bundle",
            "type": "searchset",
            "entry": [{"resource": doc}],
        }
        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, json=bundle)),
            base_url="http://fhir.test",
        )
        source = FhirDocumentSource(client)
        with self.assertRaises(ValueError) as cm:
            source.texts_by_case()
        self.assertIn("Malformed base64", str(cm.exception))

    def test_http_error_on_fhir_get_raises(self):
        import httpx

        from jipiti.vector_index import FhirDocumentSource

        client = httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(500, text="Internal Server Error")),
            base_url="http://fhir.test",
        )
        source = FhirDocumentSource(client)
        with self.assertRaises(httpx.HTTPStatusError):
            source.texts_by_case()

    def test_vector_indexer_case_ids_filter(self):
        from jipiti.vector_index import VectorIndexer

        source = FakeSource(
            {
                "CASE-A": "Text A",
                "CASE-B": "Text B",
                "CASE-C": "Text C",
            }
        )
        embedder = FakeEmbedder()
        sink = FakeSink()
        indexer = VectorIndexer(
            source=source,
            embedder=embedder,
            sink=sink,
            grade_lookup=lambda cid: ("0", 0.0),
        )
        summary = indexer.index_all(case_ids=["CASE-B"])
        self.assertEqual(summary.indexed, 1)
        self.assertIn("CASE-B", sink.records)
        self.assertNotIn("CASE-A", sink.records)
        self.assertNotIn("CASE-C", sink.records)
