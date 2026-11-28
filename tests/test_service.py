from types import SimpleNamespace
import unittest

from jipiti.models import CDGrade
from jipiti.service import AssessmentService, ClinicianSignOff, revise_assessment
from tests.test_extraction import Document


def parsed_case(content="Dnes provedena revize v celkové anestézii."):
    return SimpleNamespace(episode_id="CASE-001", documents=[Document("D5", "INP.Epikriza", 5, content)])


class AssessmentWorkflowTests(unittest.TestCase):
    def test_pipeline_fails_closed_without_calibration_artifact(self):
        result = AssessmentService().assess(parsed_case())

        self.assertEqual(result.grade, CDGrade.IIIB)
        self.assertEqual(result.traffic_light, "Red")
        self.assertIsNone(result.correctness_probability)
        self.assertEqual(result.cci, 33.7)
        self.assertEqual(result.events[0].evidence[0].char_start, 0)

    def test_missing_anesthesia_returns_iiia_iiib_candidate_set(self):
        result = AssessmentService().assess(parsed_case("Provedena revize, anestezie není uvedena."))

        self.assertEqual(result.candidate_set, (CDGrade.IIIA, CDGrade.IIIB))
        self.assertEqual(result.traffic_light, "Yellow")
        self.assertEqual(result.events[0].candidate_set, (CDGrade.IIIA, CDGrade.IIIB))

    def test_clinician_selection_creates_new_version_and_preserves_ai_draft(self):
        draft = AssessmentService().assess(parsed_case("Provedena revize, anestezie není uvedena."))
        final = revise_assessment(draft, ClinicianSignOff(
            action="select", practitioner="Practitioner/surgeon", grade="IIIa", comment_cs="Drenáž v LA."
        ))

        self.assertEqual(draft.version, 1)
        self.assertEqual(draft.status, "preliminary")
        self.assertIsNone(draft.signed_by)
        self.assertEqual(final.version, 2)
        self.assertEqual(final.status, "final")
        self.assertEqual(final.original_ai_draft_id, draft.assessment_id)
        self.assertEqual(final.replaces_assessment_id, draft.assessment_id)
        self.assertEqual(final.signed_by, "Practitioner/surgeon")
        self.assertEqual(final.grade, CDGrade.IIIA)
        self.assertEqual(final.cci, 26.2)

    def test_yellow_assessment_cannot_be_confirmed_without_selection(self):
        draft = AssessmentService().assess(parsed_case("Provedena revize, anestezie není uvedena."))
        with self.assertRaisesRegex(ValueError, "kandid"):
            revise_assessment(draft, ClinicianSignOff(action="confirm", practitioner="Practitioner/surgeon"))

    def test_manual_grade_correction_caps_higher_event_grades(self):
        draft = AssessmentService().assess(parsed_case("Provedena revize v celkové anestézii."))
        final = revise_assessment(draft, ClinicianSignOff(
            action="correct", practitioner="Practitioner/surgeon", grade="IIIa"
        ))

        self.assertEqual(final.grade, CDGrade.IIIA)
        self.assertEqual([event.grade for event in final.events], [CDGrade.IIIA])
        self.assertEqual(final.cci, 26.2)

    def test_follow_up_sentences_do_not_create_new_reoperations(self):
        case = SimpleNamespace(episode_id="CASE-FOLLOWUP", documents=[
            Document("D5", "INP.Epikriza", 5, "Indikována relaparotomie v celkové anestézii."),
            Document("D6", "INP.Epikriza", 6, "Po relaparotomii a resutuře anastomózy ATB (Meronem)."),
            Document("D7", "INP.Epikriza", 7, "Po relaparotomii a resutuře anastomózy ATB (Meronem)."),
        ])
        result = AssessmentService().assess(case)

        procedures = [i for e in result.events for i in e.interventions if i.category == "procedure"]
        medications = [e for e in result.events if any(i.category == "medication" for i in e.interventions)]
        self.assertEqual(len(procedures), 1)
        self.assertEqual(len(medications), 1)
        self.assertEqual(len(result.events), 2)
        self.assertEqual(result.grade, CDGrade.IIIB)


if __name__ == "__main__":
    unittest.main()
