import unittest
from datetime import UTC, datetime

from jipiti.fhir import build_assessment_resources, build_case_resources, transaction
from jipiti.models import CDGrade, EventReview
from jipiti.store import assessment_from_bundle
from tests.support import case, draft


class FhirAssessmentTests(unittest.TestCase):
    def test_case_and_draft_resources_are_standard_fhir_not_shadow_tables(self):
        resources = build_case_resources(case()) + build_assessment_resources(draft())
        by_type = {}
        for resource in resources:
            by_type.setdefault(resource["resourceType"], []).append(resource)

        self.assertIn("Composition", by_type)
        self.assertIn("Device", by_type)
        composition = by_type["Composition"][0]
        self.assertEqual(composition["status"], "preliminary")
        self.assertEqual(composition["author"][0]["reference"], "Device/cdc-ai-pipeline")
        self.assertEqual(composition["meta"]["security"][0]["code"], "AIAST")
        self.assertEqual(by_type["Provenance"][0]["agent"][0]["who"]["reference"], "Device/cdc-ai-pipeline")

        adverse_event = by_type["AdverseEvent"][0]
        self.assertNotIn("suspectEntity", adverse_event)
        self.assertEqual(adverse_event["identifier"]["value"], "F1")
        evidence = next(
            item for item in adverse_event["extension"] if item["url"] == "urn:jipiti:evidence-document"
        )
        self.assertEqual(
            evidence["extension"][0],
            {"url": "document", "valueReference": {"reference": "DocumentReference/CASE-DOC-001"}},
        )

        intervention = next(
            resource
            for resource in by_type["Procedure"]
            if resource.get("identifier", [{}])[0].get("value") == "F2"
        )
        target = next(
            item for item in intervention["extension"] if item["url"] == "urn:jipiti:target-finding"
        )
        self.assertEqual(target["valueReference"]["reference"], "AdverseEvent/CASE-001-qa-v1-preliminary-F1")

        context = next(
            resource
            for resource in by_type["Observation"]
            if resource.get("valueString") == "Stav po pankreatoduodenektomii."
        )
        self.assertEqual(context["code"]["coding"][0]["code"], "context-finding")
        self.assertEqual(len(by_type["AdverseEvent"]), 1)
        self.assertEqual(
            by_type["DocumentReference"][0]["content"][0]["attachment"]["contentType"],
            "text/plain; charset=utf-8",
        )
        self.assertNotIn("Clinical.Episode", repr(resources))

    def test_events_are_persisted_as_observations(self):
        resources = build_assessment_resources(draft())
        composition = next(r for r in resources if r["resourceType"] == "Composition")
        events_section = next(section for section in composition["section"] if section["title"] == "Events")
        self.assertEqual(len(events_section["entry"]), 1)
        reference = events_section["entry"][0]["reference"]
        event = next(
            r
            for r in resources
            if r["resourceType"] == "Observation" and f"Observation/{r['id']}" == reference
        )

        self.assertEqual(event["code"]["coding"][0]["code"], "complication-event")
        extensions = {item["url"]: item for item in event["extension"]}
        self.assertEqual(extensions["urn:jipiti:event-id"]["valueString"], "E1")
        finding_references = [
            item["valueReference"]["reference"]
            for item in event["extension"]
            if item["url"] == "urn:jipiti:event-finding"
        ]
        self.assertEqual(
            finding_references,
            [
                "AdverseEvent/CASE-001-qa-v1-preliminary-F1",
                "Procedure/CASE-001-qa-v1-preliminary-F2",
            ],
        )
        components = {component["code"]["coding"][0]["code"]: component for component in event["component"]}
        self.assertEqual(
            components["clavien-dindo-grade"]["valueCodeableConcept"]["coding"][0]["code"], "IIIb"
        )
        self.assertIn("event-why", components)

    def test_grade_zero_does_not_emit_fake_adverse_event(self):
        assessment = draft().model_copy(
            update={
                "grade": CDGrade.NONE,
                "candidate_set": (CDGrade.NONE,),
                "cci": 0,
                "findings": [],
                "events": [],
            }
        )
        resources = build_assessment_resources(assessment)
        self.assertNotIn("AdverseEvent", {resource["resourceType"] for resource in resources})
        composition = next(resource for resource in resources if resource["resourceType"] == "Composition")
        self.assertTrue(all(section.get("entry") for section in composition["section"]))
        provenance = next(resource for resource in resources if resource["resourceType"] == "Provenance")
        self.assertNotIn("entity", provenance)

    def test_ungrounded_evidence_has_no_document_reference_or_provenance_entity(self):
        assessment = draft()
        for finding in assessment.findings:
            for span in finding.evidence:
                span.char_start = None
                span.char_end = None

        resources = build_assessment_resources(assessment)
        adverse_event = next(r for r in resources if r["resourceType"] == "AdverseEvent")
        evidence = next(
            item for item in adverse_event["extension"] if item["url"] == "urn:jipiti:evidence-document"
        )
        urls = [item["url"] for item in evidence["extension"]]
        self.assertNotIn("document", urls)
        self.assertIn("doc-id", urls)

        provenance = next(r for r in resources if r["resourceType"] == "Provenance")
        self.assertNotIn("entity", provenance)

    def test_grade_zero_with_deviation_is_rejected(self):
        assessment = draft().model_copy(
            update={"grade": CDGrade.NONE, "candidate_set": (CDGrade.NONE,), "cci": 0}
        )
        with self.assertRaisesRegex(ValueError, "grade 0"):
            build_assessment_resources(assessment)

    def test_document_date_uses_the_operation_start_anchor(self):
        synthetic_case = case()
        synthetic_case.op_start_hour = 14.0
        document = synthetic_case.documents[0]
        document.day_offset = 1
        document.hour_offset = 12.0

        resources = build_case_resources(synthetic_case)
        document_reference = next(r for r in resources if r["resourceType"] == "DocumentReference")

        self.assertEqual(document_reference["date"], "2024-01-02T02:00:00Z")

    def test_event_observation_carries_the_decision_verdict_as_components(self):
        resources = build_assessment_resources(draft())
        observation = next(
            r
            for r in resources
            if r["resourceType"] == "Observation" and r["code"]["coding"][0]["code"] == "complication-event"
        )
        by_code: dict[str, list[dict]] = {}
        for component in observation["component"]:
            by_code.setdefault(component["code"]["coding"][0]["code"], []).append(component)

        self.assertEqual(by_code["decision-model-id"][0]["valueString"], "fake-head")
        self.assertEqual(by_code["decision-choice"][0]["valueCodeableConcept"]["coding"][0]["code"], "IIIb")
        self.assertAlmostEqual(by_code["decision-confidence"][0]["valueQuantity"]["value"], 0.82)
        probabilities = {
            next(
                item["valueCode"]
                for item in component["extension"]
                if item["url"] == "urn:jipiti:decision-grade"
            ): component["valueQuantity"]["value"]
            for component in by_code["decision-probability"]
        }
        self.assertEqual(probabilities, {"IIIa": 0.18, "IIIb": 0.82})

    def test_bundle_has_r4b_structural_shape(self):
        from fhir.resources.R4B.bundle import Bundle

        resources = build_case_resources(case()) + build_assessment_resources(draft())
        validated = Bundle.model_validate(transaction(resources))
        self.assertEqual(validated.type, "transaction")

    def test_each_resource_validates_as_r4b(self):
        from fhir.resources.R4B.adverseevent import AdverseEvent
        from fhir.resources.R4B.composition import Composition
        from fhir.resources.R4B.device import Device
        from fhir.resources.R4B.documentreference import DocumentReference
        from fhir.resources.R4B.encounter import Encounter
        from fhir.resources.R4B.observation import Observation
        from fhir.resources.R4B.patient import Patient
        from fhir.resources.R4B.procedure import Procedure
        from fhir.resources.R4B.provenance import Provenance

        classes = {
            "AdverseEvent": AdverseEvent,
            "Composition": Composition,
            "Device": Device,
            "DocumentReference": DocumentReference,
            "Encounter": Encounter,
            "Observation": Observation,
            "Patient": Patient,
            "Procedure": Procedure,
            "Provenance": Provenance,
        }
        resources = build_case_resources(case()) + build_assessment_resources(draft())

        for resource in resources:
            with self.subTest(resource=resource["resourceType"], id=resource["id"]):
                classes[resource["resourceType"]].model_validate(resource)

    def test_final_version_replaces_draft_with_clinician_provenance(self):
        final = draft().model_copy(
            update={
                "assessment_id": "CASE-001-qa-v2-final",
                "version": 2,
                "status": "final",
                "traffic_light": "Green",
                "explanation_cs": "Potvrzeno lékařem.",
                "signed_by": "Practitioner/surgeon",
                "original_ai_draft_id": "CASE-001-qa-v1-preliminary",
                "replaces_assessment_id": "CASE-001-qa-v1-preliminary",
            }
        )
        resources = build_assessment_resources(final)
        composition = next(r for r in resources if r["resourceType"] == "Composition")
        provenance = next(r for r in resources if r["resourceType"] == "Provenance")

        self.assertEqual(composition["status"], "final")
        self.assertEqual(composition["attester"][0]["party"]["reference"], "Practitioner/surgeon")
        self.assertEqual(composition["relatesTo"][0]["code"], "replaces")
        self.assertEqual(
            composition["relatesTo"][0]["targetReference"]["reference"],
            "Composition/CASE-001-qa-v1-preliminary",
        )
        self.assertEqual(provenance["agent"][0]["who"]["reference"], "Practitioner/surgeon")
        self.assertNotIn("AIAST", str(composition.get("meta", {})))
        # The clinician-owned version still records which model authored the draft it replaced.
        model_id = next(item for item in composition["extension"] if item["url"] == "urn:jipiti:model-id")
        self.assertEqual(model_id["valueString"], "fake-model")

    def test_draft_device_records_model_id_prompt_fingerprint_and_endpoint(self):
        from fhir.resources.R4B.device import Device

        resources = build_assessment_resources(draft())
        device = next(r for r in resources if r["resourceType"] == "Device")
        composition = next(r for r in resources if r["resourceType"] == "Composition")
        Device.model_validate(device)

        self.assertEqual(device["deviceName"][0]["name"], "fake-model")
        self.assertEqual(device["version"][0]["value"], "test-prompt-0001")
        extensions = {item["url"]: item.get("valueString") for item in device["extension"]}
        self.assertEqual(extensions["urn:jipiti:model-endpoint"], "https://fhir.test")
        self.assertEqual(extensions["urn:jipiti:model-provider"], "fake")
        composition_extensions = {item["url"]: item.get("valueString") for item in composition["extension"]}
        self.assertEqual(composition_extensions["urn:jipiti:prompt-fingerprint"], "test-prompt-0001")
        self.assertEqual(composition_extensions["urn:jipiti:structured-output"], "native")
        self.assertEqual(composition_extensions["urn:jipiti:decision-model-id"], "fake-head")

    def test_clinician_event_reviews_round_trip(self):
        final = draft().model_copy(
            update={
                "assessment_id": "CASE-001-qa-v2-final",
                "version": 2,
                "status": "final",
                "traffic_light": "Green",
                "signed_by": "Practitioner/surgeon",
                "events": [],
                "event_reviews": [
                    EventReview(
                        event_id="E1",
                        decision="confirmed",
                        grade="II",
                        practitioner="Practitioner/surgeon",
                        reviewed_at=datetime.now(UTC),
                    )
                ],
            }
        )
        resources = build_assessment_resources(final)
        adverse_event = next(r for r in resources if r["resourceType"] == "AdverseEvent")
        composition = next(r for r in resources if r["resourceType"] == "Composition")
        review = next(item for item in composition["extension"] if item["url"] == "urn:jipiti:event-review")

        self.assertEqual(
            next(field for field in review["extension"] if field["url"] == "event-id")["valueString"],
            "E1",
        )
        self.assertEqual(
            next(field for field in review["extension"] if field["url"] == "grade")["valueString"],
            "II",
        )
        self.assertFalse(
            any(item["url"] == "urn:jipiti:finding-triage" for item in adverse_event["extension"])
        )

        restored = assessment_from_bundle(
            {
                "resourceType": "Bundle",
                "type": "searchset",
                "entry": [{"resource": resource} for resource in resources],
            }
        )
        self.assertEqual(restored.event_reviews[0].event_id, "E1")
        self.assertEqual(restored.event_reviews[0].decision.value, "confirmed")
        self.assertEqual(restored.event_reviews[0].grade, CDGrade.II)
        self.assertEqual(restored.event_reviews[0].practitioner, "Practitioner/surgeon")

        from fhir.resources.R4B.adverseevent import AdverseEvent
        from fhir.resources.R4B.composition import Composition

        Composition.model_validate(composition)
        AdverseEvent.model_validate(adverse_event)


if __name__ == "__main__":
    unittest.main()
