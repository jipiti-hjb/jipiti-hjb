import unittest
from types import SimpleNamespace
from typing import cast

from jipiti.vector_service import CaseVectorService, VectorStorePort
from tests.test_fhir import case, draft


class FakeEmbedder:
    def __init__(self):
        self.texts = []

    def embed_passage(self, text):
        self.texts.append(text)
        return [0.01] * 384


class FakeStore:
    def __init__(self):
        self.rows = []
        self.nearest_calls = []

    def upsert(self, case_id, vector, grade, cci, digest):
        self.rows.append((case_id, vector, grade, cci, digest))

    def nearest(self, case_id, k=5):
        self.nearest_calls.append((case_id, k))
        return [
            SimpleNamespace(case_id="CASE-002", similarity=0.91, grade="II", cci=22.3, digest="jiný případ")
        ]

    def count(self):
        return len(self.rows)


class VectorServiceTests(unittest.TestCase):
    def test_indexes_clinical_text_after_assessment(self):
        embedder, store = FakeEmbedder(), FakeStore()
        service = CaseVectorService(embedder=embedder, store=cast(VectorStorePort, store))

        service.index_case(case(), draft())

        self.assertEqual(len(store.rows), 1)
        case_id, vector, grade, cci, digest = store.rows[0]
        self.assertEqual(case_id, "CASE-001")
        self.assertEqual(len(vector), 384)
        self.assertEqual(grade, "IIIb")
        self.assertEqual(cci, 33.7)
        self.assertIn("INP.Epikriza", embedder.texts[0])
        self.assertIn("Revize v CA", embedder.texts[0])
        self.assertLessEqual(len(digest), 4000)

    def test_similarity_uses_nearest_cache_results(self):
        store = FakeStore()
        service = CaseVectorService(embedder=FakeEmbedder(), store=cast(VectorStorePort, store))

        result = service.similar("CASE-001", k=3)

        self.assertEqual(store.nearest_calls, [("CASE-001", 3)])
        self.assertEqual(result[0]["case_id"], "CASE-002")
        self.assertEqual(result[0]["similarity"], 0.91)
        self.assertEqual(result[0]["grade"], "II")


if __name__ == "__main__":
    unittest.main()
