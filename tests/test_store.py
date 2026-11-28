import unittest
from unittest.mock import patch

import httpx

from jipiti.fhir import build_assessment_resources
from jipiti.store import InMemoryFhirRepository, IrisFhirRepository
from tests.test_fhir import case, draft


class FhirRepositoryTests(unittest.TestCase):
    def test_memory_repository_round_trips_from_fhir_resources(self):
        repo = InMemoryFhirRepository()
        repo.save_assessment(case(), draft())

        restored = repo.get_assessment("CASE-001")

        self.assertEqual(restored.assessment_id, "CASE-001-qa-v1-preliminary")
        self.assertEqual(restored.grade, draft().grade)
        self.assertEqual(restored.cci, draft().cci)
        self.assertEqual(restored.events[0].interventions[0].anesthesia, "CA")
        self.assertEqual(restored.events[0].evidence[0].char_start, 0)
        self.assertEqual(restored.explanation_cs, "Chybí kalibrační model.")

    def test_current_version_does_not_leak_old_metrics_or_events(self):
        from jipiti.service import ClinicianSignOff, revise_assessment

        repo = InMemoryFhirRepository()
        original = draft()
        repo.save_assessment(case(), original)
        repo.save_assessment(None, revise_assessment(original, ClinicianSignOff(
            action="correct", practitioner="Practitioner/surgeon", grade="IIIa"
        )))

        current = repo.get_assessment("CASE-001")
        history = repo.history("CASE-001")
        types = {entry["resource"]["resourceType"] for entry in history["entry"]}

        self.assertEqual(current.version, 2)
        self.assertEqual(current.traffic_light, "Green")
        self.assertEqual(current.grade.value, "IIIa")
        self.assertEqual(len(current.events), 1)
        self.assertEqual(current.events[0].grade.value, "IIIa")
        self.assertIn("Device", types)

    def test_iris_repository_uses_fhir_http_and_reconstructs_current_version(self):
        resources = build_assessment_resources(draft())
        requests = []

        def handler(request):
            requests.append(request)
            if request.method == "POST":
                self.assertEqual(request.url.path.rstrip("/"), "/fhir/r4")
                self.assertIn(b'"type":"transaction"', request.content)
                return httpx.Response(200, json={"resourceType": "Bundle", "type": "transaction-response", "entry": []})
            self.assertEqual(request.url.path, "/fhir/r4/Composition")
            return httpx.Response(200, json={
                "resourceType": "Bundle", "type": "searchset",
                "entry": [{"resource": resource} for resource in resources],
            })

        with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://iris/fhir/r4") as client:
            repo = IrisFhirRepository(client)
            repo.save_assessment(case(), draft())
            restored = repo.get_assessment("CASE-001")

        self.assertEqual([request.method for request in requests], ["POST", "GET"])
        self.assertEqual(restored.assessment_id, draft().assessment_id)
        self.assertEqual(restored.events[0].event_id, draft().events[0].event_id)


if __name__ == "__main__":
    unittest.main()
