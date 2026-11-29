import unittest
from types import SimpleNamespace

from pydantic import ValidationError

from jipiti.decision import DecisionModelUnavailable
from jipiti.models import CaseSummary, CDGrade
from jipiti.service import (
    AssessmentService,
    ClinicianSignOff,
    EventReviewInput,
    assessment_id,
    revise_assessment,
)
from tests.support import Document, FakeDecisionModel, analysis_for, multi_event_analysis


def parsed_case(content="Dnes provedena revize v celkové anestézii."):
    return SimpleNamespace(episode_id="CASE-001", documents=[Document("D5", "INP.Epikriza", 5, content)])


def open_event_draft():
    case = parsed_case("Provedena revize, anestezie není uvedena.")
    model = FakeDecisionModel(
        analysis_for(
            case.documents[0],
            grade=None,
            candidates=(CDGrade.IIIA, CDGrade.IIIB),
            missing=("anestezie",),
        )
    )
    return AssessmentService(decision_model=model).assess(case)


def assessed(content="Dnes provedena revize v celkové anestézii."):
    case = parsed_case(content)
    model = FakeDecisionModel(analysis_for(case.documents[0]))
    return AssessmentService(decision_model=model).assess(case)


class AssessmentWorkflowTests(unittest.TestCase):
    def test_pipeline_fails_closed_without_a_decision_model(self):
        with self.assertRaises(DecisionModelUnavailable):
            AssessmentService().assess(parsed_case())

    def test_pipeline_uses_decision_model_and_fails_closed_to_red(self):
        result = assessed()

        self.assertEqual(result.grade, CDGrade.IIIB)
        self.assertEqual(result.traffic_light, "Red")
        self.assertEqual(result.cci, 33.7)
        self.assertEqual(len(result.findings), 3)
        self.assertEqual(result.findings[1].target_finding_ids, ["F1"])
        self.assertTrue(result.findings[0].evidence[0].grounded)
        self.assertFalse(result.ungrounded_evidence)

    def test_draft_records_the_model_provenance(self):
        result = assessed()

        self.assertIsNotNone(result.provenance)
        assert result.provenance is not None
        self.assertEqual(result.provenance.model_id, FakeDecisionModel.descriptor.model_id)
        self.assertEqual(
            result.provenance.prompt_fingerprint,
            FakeDecisionModel.descriptor.prompt_fingerprint,
        )

    def test_multi_event_case_uses_max_grade_and_multi_event_cci(self):
        case = parsed_case("Dnes provedena revize v celkové anestézii.")
        model = FakeDecisionModel(multi_event_analysis())
        result = AssessmentService(decision_model=model).assess(case)

        self.assertEqual(result.grade, CDGrade.IIIA)
        self.assertEqual(len(result.events), 2)
        # CCI over IIIa + I is Slankamenac arithmetic, not a single-grade value.
        assert result.cci is not None
        self.assertAlmostEqual(result.cci, 27.6, places=1)
        self.assertIn("maximum přes eventy", result.explanation_cs)

    def test_ungrounded_evidence_is_kept_and_flagged(self):
        case = parsed_case("Dnes provedena revize v celkové anestézii.")
        model_output = analysis_for(case.documents[0])
        for finding in model_output.findings:
            for span in finding.evidence:
                span.char_start = None
                span.char_end = None

        result = AssessmentService(decision_model=FakeDecisionModel(model_output)).assess(case)

        self.assertTrue(result.ungrounded_evidence)
        self.assertEqual(len(result.findings), 3)
        self.assertIn("neukotvená", result.explanation_cs)

    def test_missing_anesthesia_returns_candidate_set_and_yellow(self):
        case = parsed_case("Provedena revize, anestezie není uvedena.")
        model = FakeDecisionModel(
            analysis_for(
                case.documents[0],
                grade=CDGrade.IIIA,
                candidates=(CDGrade.IIIA, CDGrade.IIIB),
                missing=("anestezie",),
            )
        )
        result = AssessmentService(decision_model=model).assess(case)

        self.assertEqual(result.candidate_set, (CDGrade.IIIA, CDGrade.IIIB))
        self.assertEqual(result.traffic_light, "Yellow")
        self.assertEqual(result.missing_information, ["anestezie"])

    def test_clinician_selection_creates_new_version_and_preserves_ai_draft(self):
        case = parsed_case("Provedena revize, anestezie není uvedena.")
        model = FakeDecisionModel(
            analysis_for(
                case.documents[0],
                grade=CDGrade.IIIA,
                candidates=(CDGrade.IIIA, CDGrade.IIIB),
                missing=("anestezie",),
            )
        )
        draft = AssessmentService(decision_model=model).assess(case)
        final = revise_assessment(
            draft,
            ClinicianSignOff(
                action="select",
                practitioner="Practitioner/surgeon",
                grade="IIIa",
                comment_cs="Drenáž v LA.",
                event_reviews=[EventReviewInput(event_id="E1", decision="confirmed")],
            ),
        )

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
        self.assertEqual(final.findings, draft.findings)

    def test_practitioner_id_rejects_path_traversal(self):
        with self.assertRaises(ValidationError):
            ClinicianSignOff(action="select", practitioner="Practitioner/..")

    def test_singleton_candidate_can_be_selected(self):
        case = parsed_case("Provedena revize, anestezie není uvedena.")
        model = FakeDecisionModel(
            analysis_for(
                case.documents[0],
                grade=None,
                candidates=(CDGrade.IIIA,),
                missing=("anestezie",),
            )
        )
        draft = AssessmentService(decision_model=model).assess(case)
        final = revise_assessment(
            draft,
            ClinicianSignOff(
                action="select",
                practitioner="Practitioner/surgeon",
                grade="IIIa",
                event_reviews=[EventReviewInput(event_id="E1", decision="confirmed")],
            ),
        )

        self.assertIsNone(draft.grade)
        self.assertEqual(draft.candidate_set, (CDGrade.IIIA,))
        self.assertEqual(final.grade, CDGrade.IIIA)
        self.assertEqual(final.status, "final")

    def test_signoff_replaces_stale_explanation_and_clears_missing_information(self):
        case = parsed_case("Provedena revize, anestezie není uvedena.")
        model = FakeDecisionModel(
            analysis_for(
                case.documents[0],
                grade=CDGrade.IIIA,
                candidates=(CDGrade.IIIA, CDGrade.IIIB),
                missing=("anestezie",),
            )
        )
        draft = AssessmentService(decision_model=model).assess(case)
        self.assertIn("Vyberte", draft.explanation_cs)

        final = revise_assessment(
            draft,
            ClinicianSignOff(
                action="select",
                practitioner="Practitioner/surgeon",
                grade="IIIa",
                event_reviews=[EventReviewInput(event_id="E1", decision="confirmed")],
            ),
        )

        self.assertNotIn("Vyberte", final.explanation_cs)
        self.assertIn("vybral", final.explanation_cs)
        self.assertEqual(final.missing_information, [])

    def test_signoff_requires_a_comment_for_ungrounded_evidence(self):
        draft = assessed()
        for finding in draft.findings:
            for span in finding.evidence:
                span.char_start = None
                span.char_end = None
        self.assertTrue(draft.ungrounded_evidence)

        with self.assertRaisesRegex(ValueError, "Neukotvené"):
            revise_assessment(
                draft,
                ClinicianSignOff(action="correct", practitioner="Practitioner/surgeon", grade="IIIa"),
            )

        final = revise_assessment(
            draft,
            ClinicianSignOff(
                action="correct",
                practitioner="Practitioner/surgeon",
                grade="IIIa",
                comment_cs="Citace ověřeny proti dokumentaci.",
            ),
        )
        self.assertEqual(final.explanation_cs, "Citace ověřeny proti dokumentaci.")

    def test_long_why_does_not_truncate_the_missing_information_warning(self):
        case = parsed_case("Provedena revize, anestezie není uvedena.")
        model = FakeDecisionModel(
            analysis_for(
                case.documents[0],
                grade=CDGrade.IIIA,
                candidates=(CDGrade.IIIA, CDGrade.IIIB),
                missing=("anestezie",),
                why="x" * 8000,
            )
        )
        result = AssessmentService(decision_model=model).assess(case)

        self.assertIn("Chybí: anestezie", result.explanation_cs)
        self.assertLessEqual(len(result.explanation_cs), 8000)

    def test_amend_after_final_creates_a_new_version(self):
        final = revise_assessment(
            assessed(),
            ClinicianSignOff(action="correct", practitioner="Practitioner/surgeon", grade="IIIa"),
        )
        amended = revise_assessment(
            final, ClinicianSignOff(action="amend", practitioner="Practitioner/surgeon", grade="II")
        )

        self.assertEqual(amended.version, 3)
        self.assertEqual(amended.status, "amended")
        self.assertEqual(amended.replaces_assessment_id, final.assessment_id)
        self.assertEqual(amended.grade, CDGrade.II)
        self.assertEqual(amended.original_ai_draft_id, final.original_ai_draft_id)

    def test_long_case_id_still_yields_fhir_safe_assessment_ids(self):
        content = "Dnes provedena revize v celkové anestézii."
        case = SimpleNamespace(
            episode_id="C" * 64,
            documents=[Document("D5", "INP.Epikriza", 5, content)],
        )
        draft = AssessmentService(decision_model=FakeDecisionModel(analysis_for(case.documents[0]))).assess(
            case
        )
        final = revise_assessment(
            draft, ClinicianSignOff(action="correct", practitioner="Practitioner/surgeon", grade="IIIa")
        )

        self.assertLessEqual(len(draft.assessment_id), 64)
        self.assertLessEqual(len(final.assessment_id), 64)
        self.assertNotEqual(draft.assessment_id, final.assessment_id)
        self.assertNotEqual(
            assessment_id("C" * 64, 1, "preliminary"),
            assessment_id("C" * 63 + "D", 1, "preliminary"),
        )

    def test_reassessment_with_changed_analysis_creates_a_new_draft_id(self):
        case = parsed_case()
        first = AssessmentService(decision_model=FakeDecisionModel(analysis_for(case.documents[0]))).assess(
            case
        )
        same = AssessmentService(decision_model=FakeDecisionModel(analysis_for(case.documents[0]))).assess(
            case
        )
        changed = AssessmentService(
            decision_model=FakeDecisionModel(analysis_for(case.documents[0], why="Jiné odůvodnění."))
        ).assess(case)

        self.assertEqual(first.assessment_id, same.assessment_id)
        self.assertNotEqual(first.assessment_id, changed.assessment_id)

    def test_manual_grade_correction_recomputes_cci_and_keeps_findings(self):
        draft = assessed()
        final = revise_assessment(
            draft, ClinicianSignOff(action="correct", practitioner="Practitioner/surgeon", grade="IIIa")
        )

        self.assertEqual(final.grade, CDGrade.IIIA)
        self.assertEqual(final.cci, 26.2)
        self.assertEqual(final.findings, draft.findings)

    def test_open_event_requires_a_clinician_decision(self):
        draft = open_event_draft()
        self.assertEqual(len(draft.events), 1)
        self.assertIsNone(draft.grade)

        with self.assertRaisesRegex(ValueError, "Události vyžadují"):
            revise_assessment(
                draft,
                ClinicianSignOff(action="select", practitioner="Practitioner/surgeon", grade="IIIa"),
            )

        final = revise_assessment(
            draft,
            ClinicianSignOff(
                action="select",
                practitioner="Practitioner/surgeon",
                grade="IIIa",
                event_reviews=[EventReviewInput(event_id=draft.events[0].event_id, decision="confirmed")],
            ),
        )

        self.assertEqual(final.status, "final")
        self.assertEqual(len(final.event_reviews), 1)
        self.assertEqual(final.event_reviews[0].event_id, "E1")
        self.assertEqual(final.event_reviews[0].practitioner, "Practitioner/surgeon")
        self.assertIsNotNone(final.event_reviews[0].reviewed_at)

    def test_worklist_counts_open_events_not_findings(self):
        draft = open_event_draft()
        summary = CaseSummary.from_assessment(draft)

        self.assertEqual(summary.event_count, 1)
        self.assertEqual(summary.finding_count, 3)
        self.assertEqual(summary.open_review_count, 1)

        final = revise_assessment(
            draft,
            ClinicianSignOff(
                action="select",
                practitioner="Practitioner/surgeon",
                grade="IIIa",
                event_reviews=[EventReviewInput(event_id="E1", decision="confirmed")],
            ),
        )
        self.assertEqual(CaseSummary.from_assessment(final).open_review_count, 0)

    def test_clear_event_does_not_require_a_review(self):
        final = revise_assessment(
            assessed(),
            ClinicianSignOff(action="select", practitioner="Practitioner/surgeon", grade="IIIb"),
        )

        self.assertEqual(final.status, "final")
        self.assertEqual(final.event_reviews, [])

    def test_review_can_dismiss_with_a_reason_and_carries_into_amendment(self):
        draft = open_event_draft()
        final = revise_assessment(
            draft,
            ClinicianSignOff(
                action="select",
                practitioner="Practitioner/surgeon",
                grade="IIIa",
                event_reviews=[
                    EventReviewInput(
                        event_id="E1",
                        decision="dismissed",
                        comment="Není pooperační komplikace.",
                    )
                ],
            ),
        )
        amended = revise_assessment(
            final, ClinicianSignOff(action="amend", practitioner="Practitioner/surgeon", grade="II")
        )

        self.assertEqual(final.event_reviews[0].decision, "dismissed")
        self.assertEqual(amended.event_reviews[0].comment, "Není pooperační komplikace.")

    def test_review_rejects_unknown_and_duplicate_events(self):
        draft = open_event_draft()
        with self.assertRaisesRegex(ValueError, "neznámé události"):
            revise_assessment(
                draft,
                ClinicianSignOff(
                    action="select",
                    practitioner="Practitioner/surgeon",
                    grade="IIIa",
                    event_reviews=[EventReviewInput(event_id="E9", decision="confirmed")],
                ),
            )

        with self.assertRaisesRegex(ValueError, "jen jednou"):
            revise_assessment(
                draft,
                ClinicianSignOff(
                    action="select",
                    practitioner="Practitioner/surgeon",
                    grade="IIIa",
                    event_reviews=[
                        EventReviewInput(event_id="E1", decision="confirmed"),
                        EventReviewInput(event_id="E1", decision="confirmed"),
                    ],
                ),
            )

    def test_dismissed_review_requires_a_comment(self):
        with self.assertRaises(ValidationError):
            EventReviewInput(event_id="E1", decision="dismissed")


if __name__ == "__main__":
    unittest.main()
