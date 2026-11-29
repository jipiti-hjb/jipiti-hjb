import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from jipiti.api import create_app
from jipiti.decision import DecisionModelError
from jipiti.demo import DemoDecisionModel
from jipiti.store import InMemoryFhirRepository
from tests.support import Document

DEMO_XML = Path(__file__).resolve().parents[1] / "data" / "cases" / "SYN-DEMO.xml"


class DemoModeTests(unittest.TestCase):
    def test_demo_mode_seeds_one_case_without_agent_configuration(self):
        with patch.dict(
            os.environ,
            {
                "JIPITI_DEMO_MODE": "1",
                "JIPITI_DEMO_XML": str(DEMO_XML),
                "JIPITI_AGENT_BASE": "",
                "JIPITI_AGENT_KEY": "",
                "JIPITI_VECTOR_ENABLED": "",
            },
            clear=False,
        ):
            repository = InMemoryFhirRepository()
            client = TestClient(create_app(repository=repository))

        health = client.get("/health").json()
        self.assertTrue(health["demo_mode"])
        self.assertEqual(health["decision_model"], "demo-fixture")

        items = client.get("/api/v1/cases").json()["items"]
        self.assertEqual([item["case_id"] for item in items], ["SYN-DEMO"])

        assessment = client.get("/api/v1/cases/SYN-DEMO").json()
        self.assertEqual(assessment["grade"], "IIIb")
        self.assertEqual(assessment["traffic_light"], "Red")
        self.assertEqual(len(assessment["events"]), 1)

        context = client.get("/api/v1/cases/SYN-DEMO/context").json()
        self.assertTrue(context["documents"])

        response = client.post(
            "/api/v1/cases/SYN-DEMO/sign-off",
            json={
                "action": "select",
                "practitioner": "Practitioner/demo",
                "grade": "IIIb",
                "comment_cs": "Demo sign-off.",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "final")
        self.assertEqual(response.json()["traffic_light"], "Green")

    def test_demo_model_rejects_other_cases(self):
        document = Document("OTHER-D001", "INP.Epikriza", 5, "Revize v celkové anestézii.")
        with self.assertRaises(DecisionModelError):
            DemoDecisionModel().analyze([document])


if __name__ == "__main__":
    unittest.main()
