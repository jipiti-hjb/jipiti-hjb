import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from jipiti.api import create_app
from jipiti.decision import DecisionModelError
from jipiti.models import CDGrade
from jipiti.store import AssessmentCorrupt, InMemoryFhirRepository
from tests.support import FakeDecisionModel, analysis_for, case, draft


class _CorruptRepository(InMemoryFhirRepository):
    def get_assessment(self, case_id):
        raise AssessmentCorrupt("secret clinical text")


class _FailingModel:
    descriptor = FakeDecisionModel.descriptor

    def analyze(self, documents):
        raise DecisionModelError("secret provider message")


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.repo = InMemoryFhirRepository()
        self.parsed = case("Revize v celkové anestezii.")
        self.client = TestClient(
            create_app(
                repository=self.repo,
                parser=lambda xml: self.parsed,
                decision_model=FakeDecisionModel(analysis_for(self.parsed.documents[0])),
            )
        )

    def test_xml_assessment_and_audit_history_are_available_to_frontend(self):
        response = self.client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments />",
            headers={"Content-Type": "application/xml"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["status"], "preliminary")
        self.assertEqual(body["grade"], "IIIb")
        self.assertEqual(body["traffic_light"], "Red")
        self.assertEqual(len(body["findings"]), 3)
        self.assertFalse(body["ungrounded_evidence"])
        self.assertTrue(
            self.client.get("/api/v1/cases/CASE-001").json()["assessment_id"].startswith("CASE-001-qa-")
        )

        history = self.client.get("/api/v1/cases/CASE-001/history").json()
        self.assertEqual(history["resourceType"], "Bundle")
        resource_types = {entry["resource"]["resourceType"] for entry in history["entry"]}
        self.assertIn("Composition", resource_types)
        self.assertIn("Provenance", resource_types)

        context = self.client.get("/api/v1/cases/CASE-001/context").json()
        self.assertEqual(context["case_id"], "CASE-001")
        self.assertEqual(context["sex"], "žena")
        self.assertEqual(context["age"], 64)
        self.assertEqual(context["operation_titles"], ["Pankreatoduodenektomie"])
        self.assertEqual(len(context["documents"]), 1)
        self.assertEqual(context["documents"][0]["doc_id"], "CASE-DOC-001")
        self.assertIn("Revize", context["documents"][0]["content"])

    def test_signoff_response_is_owned_by_clinician(self):
        self.repo.save_revision(draft())
        response = self.client.post(
            "/api/v1/cases/CASE-001/sign-off",
            json={
                "action": "correct",
                "practitioner": "Practitioner/surgeon",
                "grade": "IIIa",
                "comment_cs": "Odborná kontrola dokumentace.",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["version"], 2)
        self.assertEqual(body["signed_by"], "Practitioner/surgeon")
        self.assertEqual(self.repo.get_assessment("CASE-001").status, "final")

    def test_case_worklist_returns_latest_summary(self):
        self.repo.save_revision(draft())
        response = self.client.get("/api/v1/cases")

        self.assertEqual(response.status_code, 200, response.text)
        items = response.json()["items"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["case_id"], "CASE-001")
        self.assertEqual(items[0]["status"], "preliminary")
        self.assertEqual(items[0]["grade"], "IIIb")
        self.assertEqual(items[0]["finding_count"], 3)
        self.assertEqual(items[0]["open_review_count"], 0)

    def test_unowned_missing_case_is_404(self):
        self.assertEqual(self.client.get("/api/v1/cases/UNKNOWN").status_code, 404)

    def test_demo_xml_accepts_explicit_case_id_from_ingest_service(self):
        from pathlib import Path

        repo = InMemoryFhirRepository()
        client = TestClient(create_app(repository=repo, decision_model=FakeDecisionModel()))
        xml = (Path(__file__).parents[1] / "data/cases/SYN-DEMO.xml").read_bytes()
        response = client.post(
            "/api/v1/cases/assess",
            content=xml,
            headers={
                "Content-Type": "application/xml",
                "X-Case-ID": "SYN-DEMO",
            },
        )

        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["case_id"], "SYN-DEMO")
        self.assertEqual(repo.get_assessment("SYN-DEMO").grade, CDGrade.IIIB)

    def test_invalid_explicit_case_id_is_rejected(self):
        response = self.client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments />",
            headers={
                "Content-Type": "application/xml",
                "X-Case-ID": "../../etc/passwd",
            },
        )
        self.assertEqual(response.status_code, 422)

    def test_malformed_xml_is_a_client_error(self):
        client = TestClient(
            create_app(
                repository=InMemoryFhirRepository(),
                decision_model=FakeDecisionModel(),
            )
        )
        response = client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments>",
            headers={"Content-Type": "application/xml", "X-Case-ID": "SYN-DEMO"},
        )
        self.assertEqual(response.status_code, 422)

    def test_oversized_xml_body_is_rejected(self):
        with patch("jipiti.api.MAX_XML_BYTES", 10):
            response = self.client.post(
                "/api/v1/cases/assess",
                content=b"<PatientDocuments />",
                headers={"Content-Type": "application/xml"},
            )
        self.assertEqual(response.status_code, 413)

    def test_corrupt_fhir_record_does_not_leak_internals_or_report_404(self):
        client = TestClient(create_app(repository=_CorruptRepository(), decision_model=FakeDecisionModel()))
        response = client.get("/api/v1/cases/CASE-001")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("secret", response.text)

    def test_model_failure_does_not_leak_provider_text(self):
        client = TestClient(
            create_app(
                repository=InMemoryFhirRepository(),
                parser=lambda xml, **kwargs: case(),
                decision_model=_FailingModel(),
            )
        )
        response = client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments />",
            headers={"Content-Type": "application/xml", "X-Case-ID": "SYN-DEMO"},
        )
        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret", response.text)

    def test_confirm_is_rejected_by_the_signoff_contract(self):
        self.repo.save_revision(draft())
        response = self.client.post(
            "/api/v1/cases/CASE-001/sign-off",
            json={"action": "confirm", "practitioner": "Practitioner/surgeon"},
        )
        self.assertEqual(response.status_code, 422)

    def test_health_reports_the_configured_model_and_prompt(self):
        body = self.client.get("/health").json()

        self.assertEqual(body["decision_model"], "fake-model")
        self.assertEqual(body["decision_model_prompt"], "test-prompt-0001")
        self.assertIsNone(body["decision_head"])
        self.assertEqual(body["structured_output"], "native")
        self.assertEqual(body["decision_model_endpoint"], "https://fhir.test")

    def test_unconfigured_decision_model_fails_closed(self):
        parsed = case()
        with (
            patch.dict(os.environ, {"JIPITI_DEMO_MODE": "0"}, clear=False),
            patch("jipiti.api.PydanticAIDecisionModel.from_env", return_value=None),
        ):
            client = TestClient(
                create_app(
                    repository=InMemoryFhirRepository(),
                    parser=lambda xml: parsed,
                )
            )
        response = client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments />",
            headers={
                "Content-Type": "application/xml",
            },
        )
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
