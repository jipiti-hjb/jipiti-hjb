import unittest
from datetime import UTC, datetime

import httpx

from jipiti.fhir import build_assessment_resources
from jipiti.models import CDGrade, EventReview, EventReviewDecision, FindingKind
from jipiti.store import (
    AssessmentCorrupt,
    InMemoryFhirRepository,
    IrisFhirRepository,
    assessment_from_bundle,
)
from tests.support import case, draft


class FhirRepositoryTests(unittest.TestCase):
    def test_memory_repository_round_trips_from_fhir_resources(self):
        repo = InMemoryFhirRepository()
        repo.create_assessment(case(), draft())

        restored = repo.get_assessment("CASE-001")

        self.assertEqual(restored.assessment_id, "CASE-001-qa-v1-preliminary")
        self.assertEqual(restored.grade, draft().grade)
        self.assertEqual(restored.cci, draft().cci)
        self.assertEqual(restored.why, draft().why)
        self.assertEqual(len(restored.findings), 3)
        self.assertEqual(restored.findings[0].kind, FindingKind.DEVIATION)
        self.assertEqual(restored.findings[1].kind, FindingKind.INTERVENTION)
        self.assertEqual(restored.findings[2].kind, FindingKind.CONTEXT)
        self.assertEqual(restored.findings[1].target_finding_ids, ["F1"])
        self.assertEqual(restored.findings[0].evidence[0].char_start, 0)
        self.assertEqual(restored.explanation_cs, "Chybí kalibrační model.")
        self.assertEqual(restored.provenance, draft().provenance)
        # Event verdicts reconstruct from the persisted complication-event Observations.
        self.assertEqual(len(restored.events), 1)
        self.assertEqual(restored.events[0].finding_ids, ["F1", "F2"])
        self.assertEqual(restored.events[0].event_id, "E1")
        self.assertEqual(restored.events[0].assessment.grade, CDGrade.IIIB)
        self.assertEqual(restored.events[0].assessment.candidate_grades, [CDGrade.IIIB])
        self.assertEqual(restored.events[0].assessment.why, draft().events[0].assessment.why)
        # The typed-decision verdict survives the FHIR round-trip, not just its prose.
        self.assertEqual(restored.events[0].assessment.decision, draft().events[0].assessment.decision)

    def test_ungrounded_evidence_round_trips_as_flagged(self):
        assessment = draft()
        for finding in assessment.findings:
            for span in finding.evidence:
                span.char_start = None
                span.char_end = None

        repo = InMemoryFhirRepository()
        repo.create_assessment(case(), assessment)
        restored = repo.get_assessment("CASE-001")

        self.assertTrue(restored.ungrounded_evidence)
        self.assertFalse(restored.findings[0].evidence[0].grounded)
        self.assertEqual(restored.findings[0].evidence[0].doc_id, "CASE-DOC-001")

    def test_corrupt_fhir_record_raises_a_corrupt_error_not_not_found(self):
        resources = build_assessment_resources(draft())
        traffic = next(
            resource
            for resource in resources
            if resource.get("resourceType") == "Observation"
            and resource.get("code", {}).get("coding", [{}])[0].get("code") == "traffic-light"
        )
        traffic.pop("valueCodeableConcept")

        with self.assertRaises(AssessmentCorrupt):
            assessment_from_bundle(
                {
                    "resourceType": "Bundle",
                    "type": "searchset",
                    "entry": [{"resource": resource} for resource in resources],
                }
            )

    def test_forward_target_in_fhir_is_rejected(self):
        resources = build_assessment_resources(draft())
        intervention = next(
            resource
            for resource in resources
            if resource.get("resourceType") == "Procedure"
            and any(item.get("valueString") == "F2" for item in resource.get("extension", []))
        )
        target_extension = next(
            item for item in intervention["extension"] if item["url"] == "urn:jipiti:target-finding"
        )
        target_extension["valueReference"]["reference"] = "Observation/CASE-001-qa-v1-preliminary-F3"

        with self.assertRaises(AssessmentCorrupt):
            assessment_from_bundle(
                {
                    "resourceType": "Bundle",
                    "type": "searchset",
                    "entry": [{"resource": resource} for resource in resources],
                }
            )

    def test_duplicate_finding_ids_in_fhir_are_rejected(self):
        resources = build_assessment_resources(draft())
        intervention = next(
            resource
            for resource in resources
            if resource.get("resourceType") == "Procedure"
            and any(item.get("valueString") == "F2" for item in resource.get("extension", []))
        )
        finding_id_extension = next(
            item for item in intervention["extension"] if item["url"] == "urn:jipiti:finding-id"
        )
        finding_id_extension["valueString"] = "F1"

        with self.assertRaises(AssessmentCorrupt):
            assessment_from_bundle(
                {
                    "resourceType": "Bundle",
                    "type": "searchset",
                    "entry": [{"resource": resource} for resource in resources],
                }
            )

    def test_unresolved_single_candidate_round_trips(self):
        assessment = draft().model_copy(
            update={
                "grade": None,
                "candidate_set": (CDGrade.IIIA,),
                "cci": None,
                "missing_information": ["anestezie"],
            }
        )
        repo = InMemoryFhirRepository()
        repo.create_assessment(case(), assessment)
        restored = repo.get_assessment("CASE-001")

        self.assertIsNone(restored.grade)
        self.assertEqual(restored.candidate_set, (CDGrade.IIIA,))
        self.assertEqual(restored.missing_information, ["anestezie"])

    def test_current_version_does_not_leak_old_metrics_or_findings(self):
        from jipiti.service import ClinicianSignOff, revise_assessment

        repo = InMemoryFhirRepository()
        original = draft()
        repo.create_assessment(case(), original)
        repo.save_revision(
            revise_assessment(
                original,
                ClinicianSignOff(action="correct", practitioner="Practitioner/surgeon", grade="IIIa"),
            ),
        )

        current = repo.get_assessment("CASE-001")
        history = repo.history("CASE-001")
        types = {entry["resource"]["resourceType"] for entry in history["entry"]}

        self.assertEqual(current.version, 2)
        self.assertEqual(current.traffic_light, "Green")
        self.assertEqual(current.grade, CDGrade.IIIA)
        self.assertEqual(len(current.findings), 3)
        self.assertEqual(current.cci, 26.2)
        self.assertIn("Device", types)

    def test_newer_preliminary_draft_wins_when_versions_tie(self):
        repo = InMemoryFhirRepository()
        older = draft().model_copy(update={"assessment_id": "CASE-001-qa-old-preliminary"})
        newer = draft().model_copy(
            update={"assessment_id": "CASE-001-qa-new-preliminary", "why": "Novější návrh."}
        )
        repo.create_assessment(case(), older)
        repo.save_revision(newer)
        for resource in repo.resources.values():
            if resource.get("resourceType") != "Composition":
                continue
            resource["date"] = (
                "2024-01-01T00:00:00Z"
                if resource["id"] == "CASE-001-qa-old-preliminary"
                else "2024-01-02T00:00:00Z"
            )

        current = repo.get_assessment("CASE-001")

        self.assertEqual(current.assessment_id, "CASE-001-qa-new-preliminary")
        self.assertEqual(current.why, "Novější návrh.")

    def test_clinician_owned_version_has_no_ai_event_verdicts(self):
        from jipiti.service import ClinicianSignOff, revise_assessment

        original = draft()
        repo = InMemoryFhirRepository()
        repo.create_assessment(case(), original)
        repo.save_revision(
            revise_assessment(
                original,
                ClinicianSignOff(action="correct", practitioner="Practitioner/surgeon", grade="IIIa"),
            ),
        )

        restored = repo.get_assessment("CASE-001")

        self.assertEqual(restored.events, [])
        self.assertEqual(restored.grade, CDGrade.IIIA)

    def test_preliminary_bundle_without_event_resources_is_corrupt(self):
        resources = [
            resource
            for resource in build_assessment_resources(draft())
            if resource.get("code", {}).get("coding", [{}])[0].get("code") != "complication-event"
        ]
        composition = next(r for r in resources if r["resourceType"] == "Composition")
        composition["section"] = [
            section for section in composition["section"] if section.get("title") != "Events"
        ]

        with self.assertRaises(AssessmentCorrupt):
            assessment_from_bundle(
                {
                    "resourceType": "Bundle",
                    "type": "searchset",
                    "entry": [{"resource": resource} for resource in resources],
                }
            )

    def test_newest_draft_wins_when_versions_tie(self):
        first = draft().model_copy(update={"assessment_id": "CASE-001-qa-aaaaaaaa-preliminary"})
        second = draft().model_copy(update={"assessment_id": "CASE-001-qa-bbbbbbbb-preliminary"})
        repo = InMemoryFhirRepository()
        repo.create_assessment(case(), second)
        repo.save_revision(first)
        repo.resources[("Composition", first.assessment_id)]["date"] = "2026-01-01T00:00:00Z"
        repo.resources[("Composition", second.assessment_id)]["date"] = "2026-06-01T00:00:00Z"

        restored = repo.get_assessment("CASE-001")

        self.assertEqual(restored.assessment_id, second.assessment_id)

    def test_event_reviews_round_trip_on_a_clinician_version(self):
        review = EventReview(
            event_id="E1",
            decision=EventReviewDecision.NEEDS_INFORMATION,
            grade=CDGrade.II,
            comment="Chybí anestezie.",
            practitioner="Practitioner/surgeon",
            reviewed_at=datetime(2024, 1, 2, 8, tzinfo=UTC),
        )
        assessment = draft().model_copy(
            update={
                "events": [],
                "event_reviews": [review],
                "status": "final",
                "signed_by": "Practitioner/surgeon",
                "grade": CDGrade.IIIB,
                "candidate_set": (CDGrade.IIIB,),
                "traffic_light": "Green",
            }
        )
        repo = InMemoryFhirRepository()
        repo.create_assessment(case(), assessment)

        restored = repo.get_assessment("CASE-001")

        self.assertEqual(restored.events, [])
        self.assertEqual(restored.event_reviews[0].event_id, "E1")
        self.assertEqual(restored.event_reviews[0].decision, EventReviewDecision.NEEDS_INFORMATION)
        self.assertEqual(restored.event_reviews[0].grade, CDGrade.II)
        self.assertEqual(restored.event_reviews[0].comment, "Chybí anestezie.")

    def test_iris_repository_uses_fhir_http_and_reconstructs_current_version(self):
        resources = build_assessment_resources(draft())
        requests = []

        def handler(request):
            requests.append(request)
            if request.method == "POST":
                self.assertEqual(request.url.path.rstrip("/"), "/fhir/r4")
                self.assertIn(b'"type":"transaction"', request.content)
                body = request.content.decode()
                self.assertIn('"Composition"', body)
                self.assertIn('"AdverseEvent"', body)
                self.assertIn('"Provenance"', body)
                return httpx.Response(
                    200, json={"resourceType": "Bundle", "type": "transaction-response", "entry": []}
                )
            self.assertEqual(request.url.path, "/fhir/r4/Composition")
            self.assertEqual(request.url.params.get("identifier"), "urn:jipiti:case|CASE-001")
            self.assertIn("Composition:entry", request.url.params.get_list("_include"))
            self.assertEqual(request.url.params.get("_revinclude"), "Provenance:target")
            return httpx.Response(
                200,
                json={
                    "resourceType": "Bundle",
                    "type": "searchset",
                    "entry": [{"resource": resource} for resource in resources],
                },
            )

        with httpx.Client(transport=httpx.MockTransport(handler), base_url="http://iris/fhir/r4") as client:
            repo = IrisFhirRepository(client)
            repo.create_assessment(case(), draft())
            restored = repo.get_assessment("CASE-001")

        self.assertEqual([request.method for request in requests], ["POST", "GET"])
        self.assertEqual(restored.assessment_id, draft().assessment_id)
        self.assertEqual(restored.findings[0].finding_id, "F1")


if __name__ == "__main__":
    unittest.main()
