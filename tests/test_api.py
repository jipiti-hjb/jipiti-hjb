import unittest
from types import SimpleNamespace

from fastapi.testclient import TestClient

from jipiti.api import create_app
from jipiti.store import InMemoryFhirRepository
from tests.test_extraction import Document
from tests.test_fhir import draft


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryFhirRepository()
        parsed = SimpleNamespace(
            episode_id="CASE-001", sex="žena", age=64, diagnosis_code="C250",
            admit_day=-1, discharge_day=6, operation_titles=["PD"],
            documents=[Document("D5", "INP.Epikriza", 5, "Revize v celkové anestézii.")],
        )
        self.client = TestClient(create_app(repository=self.repo, parser=lambda xml: parsed))

    def test_xml_assessment_and_audit_history_are_available_to_frontend(self):
        response = self.client.post("/api/v1/cases/assess", content=b"<PatientDocuments />", headers={"Content-Type": "application/xml"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["status"], "preliminary")
        self.assertEqual(body["grade"], "IIIb")
        self.assertEqual(body["traffic_light"], "Red")
        self.assertEqual(self.client.get("/api/v1/cases/CASE-001").json()["assessment_id"], "CASE-001-qa-v1-preliminary")

        history = self.client.get("/api/v1/cases/CASE-001/history").json()
        self.assertEqual(history["resourceType"], "Bundle")
        resource_types = {entry["resource"]["resourceType"] for entry in history["entry"]}
        self.assertIn("Composition", resource_types)
        self.assertIn("Provenance", resource_types)

        context = self.client.get("/api/v1/cases/CASE-001/context").json()
        self.assertEqual(context["case_id"], "CASE-001")
        self.assertEqual(context["sex"], "žena")
        self.assertEqual(context["age"], 64)
        self.assertEqual(context["operation_titles"], ["PD"])
        self.assertEqual(len(context["documents"]), 1)
        self.assertEqual(context["documents"][0]["doc_id"], "D5")
        self.assertIn("Revize", context["documents"][0]["content"])

    def test_signoff_response_is_owned_by_clinician(self):
        self.repo.save_assessment(None, draft())
        response = self.client.post("/api/v1/cases/CASE-001/sign-off", json={
            "action": "correct", "practitioner": "Practitioner/surgeon",
            "grade": "IIIa", "comment_cs": "Odborná kontrola dokumentace.",
        })
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["version"], 2)
        self.assertEqual(body["signed_by"], "Practitioner/surgeon")
        self.assertEqual(self.repo.get_assessment("CASE-001").status, "final")

    def test_unowned_missing_case_is_404(self):
        self.assertEqual(self.client.get("/api/v1/cases/UNKNOWN").status_code, 404)

    def test_demo_xml_accepts_explicit_case_id_from_ingest_service(self):
        from pathlib import Path
        from jipiti.api import create_app
        from jipiti.store import InMemoryFhirRepository

        repo = InMemoryFhirRepository()
        client = TestClient(create_app(repository=repo))
        xml = (Path(__file__).parents[1] / "data/cases/SYN-DEMO.xml").read_bytes()
        response = client.post("/api/v1/cases/assess", content=xml, headers={
            "Content-Type": "application/xml", "X-Case-ID": "SYN-DEMO",
        })

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["case_id"], "SYN-DEMO")
        self.assertEqual(repo.get_assessment("SYN-DEMO").grade.value, "IIIb")

    def test_invalid_explicit_case_id_is_rejected(self):
        response = self.client.post("/api/v1/cases/assess", content=b"<PatientDocuments />", headers={
            "Content-Type": "application/xml", "X-Case-ID": "../../etc/passwd",
        })
        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
