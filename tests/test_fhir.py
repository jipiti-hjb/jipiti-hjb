from types import SimpleNamespace
import unittest

from jipiti.fhir import build_assessment_resources, build_case_resources
from jipiti.models import CDGrade, ComplicationEvent, Deviation, EvidenceSpan, Intervention, QualityAssessment


def case():
    doc = SimpleNamespace(
        doc_id="CASE-DOC-001", typ_dokumentu="INP.Epikriza", day_offset=4,
        hour_offset=96.0, reason="clinical-note", note="kontrola", content="Revize v CA.",
        retrieve_failed=False, is_duplicate=False,
    )
    return SimpleNamespace(
        episode_id="CASE-001", sex="žena", age=64, diagnosis_code="C250",
        admit_day=-1, discharge_day=7, operation_titles=["Pankreatoduodenektomie"],
        documents=[doc],
    )


def draft():
    event = ComplicationEvent(
        event_id="CASE-EV-001", day_offset=4,
        deviation=Deviation(description="Kolekce"),
        interventions=[Intervention(description="Revize", category="procedure", anesthesia="CA")],
        evidence=[EvidenceSpan(doc_id="CASE-DOC-001", text="Revize v CA.", char_start=0, char_end=12)],
        grade=CDGrade.IIIB, candidate_set=(CDGrade.IIIB,), rule_reason="Intervence v CA.",
    )
    return QualityAssessment(
        assessment_id="CASE-001-qa-v1-preliminary", case_id="CASE-001", version=1,
        status="preliminary", traffic_light="Red", explanation_cs="Chybí kalibrační model.",
        grade=CDGrade.IIIB, candidate_set=(CDGrade.IIIB,), cci=33.7, events=[event],
    )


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
        evidence = next(item for item in adverse_event["extension"] if item["url"] == "urn:jipiti:evidence-document")
        self.assertEqual(evidence["extension"][0], {"url": "document", "valueReference": {"reference": "DocumentReference/CASE-DOC-001"}})
        self.assertEqual(len(by_type["AdverseEvent"]), 1)
        self.assertEqual(by_type["DocumentReference"][0]["content"][0]["attachment"]["contentType"], "text/plain; charset=utf-8")
        self.assertNotIn("Clinical.Episode", repr(resources))

    def test_grade_zero_does_not_emit_fake_adverse_event(self):
        assessment = draft().model_copy(update={
            "grade": CDGrade.NONE, "candidate_set": (CDGrade.NONE,), "cci": 0, "events": []
        })
        resources = build_assessment_resources(assessment)
        self.assertNotIn("AdverseEvent", {resource["resourceType"] for resource in resources})
        composition = next(resource for resource in resources if resource["resourceType"] == "Composition")
        self.assertTrue(all(section.get("entry") for section in composition["section"]))
        provenance = next(resource for resource in resources if resource["resourceType"] == "Provenance")
        self.assertNotIn("entity", provenance)

    def test_bundle_has_r4b_structural_shape(self):
        from fhir.resources.R4B.bundle import Bundle
        from jipiti.fhir import build_case_resources, transaction
        resources = build_case_resources(case()) + build_assessment_resources(draft())
        validated = Bundle.model_validate(transaction(resources))
        self.assertEqual(validated.type, "transaction")

    def test_final_version_replaces_draft_with_clinician_provenance(self):
        final = draft().model_copy(update={
            "assessment_id": "CASE-001-qa-v2-final", "version": 2, "status": "final",
            "traffic_light": "Green", "explanation_cs": "Potvrzeno lékařem.",
            "signed_by": "Practitioner/surgeon", "original_ai_draft_id": "CASE-001-qa-v1-preliminary",
            "replaces_assessment_id": "CASE-001-qa-v1-preliminary",
        })
        resources = build_assessment_resources(final)
        composition = next(r for r in resources if r["resourceType"] == "Composition")
        provenance = next(r for r in resources if r["resourceType"] == "Provenance")

        self.assertEqual(composition["status"], "final")
        self.assertEqual(composition["attester"][0]["party"]["reference"], "Practitioner/surgeon")
        self.assertEqual(composition["relatesTo"][0]["code"], "replaces")
        self.assertEqual(composition["relatesTo"][0]["targetReference"]["reference"], "Composition/CASE-001-qa-v1-preliminary")
        self.assertEqual(provenance["agent"][0]["who"]["reference"], "Practitioner/surgeon")
        self.assertNotIn("AIAST", str(composition.get("meta", {})))


if __name__ == "__main__":
    unittest.main()
