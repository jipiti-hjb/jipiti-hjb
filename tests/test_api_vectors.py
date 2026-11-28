import unittest
from types import SimpleNamespace

from fastapi.testclient import TestClient

from jipiti.api import create_app
from jipiti.store import InMemoryFhirRepository
from tests.test_extraction import Document


class FakeVectors:
    def __init__(self):
        self.indexed = []
        self.calls = []

    def index_case(self, case, assessment):
        self.indexed.append((case.episode_id, assessment.grade.value))

    def similar(self, case_id, k=5):
        self.calls.append((case_id, k))
        return [{"case_id": "CASE-002", "similarity": 0.93, "grade": "II", "cci": 22.3, "digest": "CASE-002 | II"}]

    def count(self):
        return 2


class ApiVectorTests(unittest.TestCase):
    def setUp(self):
        self.vectors = FakeVectors()
        parsed = SimpleNamespace(
            episode_id="CASE-001", sex="žena", age=64, diagnosis_code="C250",
            admit_day=-1, discharge_day=6, operation_titles=["PD"],
            documents=[Document("D5", "INP.Epikriza", 5, "Revize v celkové anestézii.")],
        )
        self.client = TestClient(create_app(
            repository=InMemoryFhirRepository(), parser=lambda xml: parsed,
            vector_service=self.vectors,
        ))

    def test_assessment_indexes_case_and_similarity_endpoint_returns_matches(self):
        response = self.client.post(
            "/api/v1/cases/assess", content=b"<PatientDocuments />",
            headers={"Content-Type": "application/xml"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(self.vectors.indexed, [("CASE-001", "IIIb")])

        similar = self.client.get("/api/v1/cases/CASE-001/similar?k=3")
        self.assertEqual(similar.status_code, 200, similar.text)
        self.assertEqual(similar.json()["items"][0]["case_id"], "CASE-002")
        self.assertEqual(self.vectors.calls, [("CASE-001", 3)])

    def test_similarity_is_503_when_iris_vectors_are_not_configured(self):
        client = TestClient(create_app(repository=InMemoryFhirRepository(), vector_service=None))
        self.assertEqual(client.get("/api/v1/cases/CASE-001/similar").status_code, 503)

    def test_browser_preflight_is_allowed_for_local_frontend(self):
        response = self.client.options("/api/v1/cases/assess", headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-case-id",
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:3000")
        self.assertIn("x-case-id", response.headers["access-control-allow-headers"].lower())


if __name__ == "__main__":
    unittest.main()
