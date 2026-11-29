"""The deterministic structural floor: it may raise or challenge a grade, never lower it."""

import unittest

from jipiti.models import CaseAnalysis, CDGrade
from jipiti.service import AssessmentService
from jipiti.structural import structural_grade
from tests.support import Document, FakeDecisionModel, case


def doc(content: str, typ: str = "INP.Epikriza", day: int = 3, doc_id: str = "D1") -> Document:
    return Document(doc_id, typ, day, content)


class StructuralGradeTest(unittest.TestCase):
    def test_single_organ_support_is_iva(self):
        result = structural_grade([doc("ORIM: CVVHDF, kreatinin 400, oběhově stabilní.")])
        self.assertEqual(result.grade, "IVa")
        self.assertTrue(result.hits)
        self.assertEqual(result.hits[0].doc_id, "D1")

    def test_two_supports_is_ivb(self):
        result = structural_grade([doc("Na UPV, CVVHDF, bez vazopresorů.")])
        self.assertEqual(result.grade, "IVb")

    def test_second_operative_protocol_is_iiib(self):
        docs = [
            doc("Pankreatoduodenektomie, peroperačně bez komplikací.", "OPE.Protokol", 0, "P1"),
            doc("Relaparotomie pro krvácení, hemostáza.", "OPE.Protokol", 6, "P2"),
        ]
        result = structural_grade(docs)
        self.assertEqual(result.grade, "IIIb")
        self.assertEqual(result.rule, "reoperation protocol after the index operation")

    def test_local_anaesthesia_is_iiia(self):
        result = structural_grade([doc("Provedena drenáž v LA, evakuováno 300 ml hnisu.")])
        self.assertEqual(result.grade, "IIIa")

    def test_negated_pressor_does_not_fire(self):
        result = structural_grade([doc("Oběhově stabilní, bez vazopresoru, diuréza zachovalá.")])
        self.assertEqual(result.grade, "0")

    def test_discharge_summary_is_not_read(self):
        result = structural_grade([doc("Dne D+20 exitus letalis.", "INP.ZaverecnaZprava", 20, "Z1")])
        self.assertNotEqual(result.grade, "V")

    def test_antibiotic_prophylaxis_is_not_grade_ii(self):
        result = structural_grade(
            [doc("ATB profylaxe: cefazolin 2 g i.v. při úvodu, opakováno po 4 h.", "OPE.Protokol", 0)]
        )
        self.assertEqual(result.grade, "0")


class _StubModel:
    descriptor = FakeDecisionModel.descriptor

    def __init__(self, analysis: CaseAnalysis) -> None:
        self._analysis = analysis

    def analyze(self, documents):
        return self._analysis


class StructuralFloorInServiceTest(unittest.TestCase):
    def test_structural_hit_without_a_finding_becomes_a_candidate_and_yellow(self):
        service = AssessmentService(decision_model=_StubModel(CaseAnalysis(findings=[], events=[])))
        result = service.assess(case("ORIM: CVVHDF zahájena, překlad na ORIM."))
        self.assertIsNone(result.grade)
        self.assertEqual(result.traffic_light, "Yellow")
        self.assertIn(CDGrade.IVA, result.candidate_set)
        structural_check = result.structural_check
        if structural_check is None:
            self.fail("structural check missing")
        self.assertEqual(structural_check.grade, "IVa")
        self.assertTrue(result.missing_information)

    def test_structural_check_never_lowers_a_model_grade(self):
        service = AssessmentService(decision_model=_StubModel(CaseAnalysis(findings=[], events=[])))
        result = service.assess(case("Rána klidná, převazy 2x denně."))
        structural_check = result.structural_check
        if structural_check is None:
            self.fail("structural check missing")
        self.assertEqual(structural_check.grade, "I")


if __name__ == "__main__":
    unittest.main()
