import unittest

from pydantic import ValidationError

from jipiti.extraction import EvidenceError, align_span, resolve_analysis
from jipiti.models import (
    Assessment,
    CDGrade,
    DocumentAnalysis,
    EvidenceSpan,
    Finding,
    FindingKind,
)
from tests.support import Document, analysis


class ExtractionTests(unittest.TestCase):
    def test_span_alignment_maps_czech_whitespace_without_dropping_evidence(self):
        text = "První řádek.\r\nDrenáž\u00a0provedena\r\nv   lokální anestézii."
        quote = "Drenáž provedena v lokální anestézii."
        span = align_span("DOC", text, quote)

        self.assertTrue(span.grounded)
        self.assertEqual(
            text[span.char_start : span.char_end], "Drenáž\u00a0provedena\r\nv   lokální anestézii."
        )
        self.assertFalse(align_span("DOC", text, "Neexistující důkaz").grounded)

    def test_resolve_analysis_fills_offsets_and_rejects_unknown_quote(self):
        document = Document("DOC", "INP.Epikriza", 4, "Drenáž provedena v lokální anestézii.")
        resolved = resolve_analysis([document], analysis(quote=document.content, doc_id="DOC"))

        span = resolved.findings[0].evidence[0]
        self.assertTrue(span.grounded)
        self.assertEqual(span.char_start, 0)
        self.assertEqual(span.text, document.content)

        with self.assertRaises(EvidenceError):
            resolve_analysis([document], analysis(quote="Neexistující citace.", doc_id="DOC"))

    def test_path_like_document_id_is_rejected(self):
        with self.assertRaises(ValidationError):
            EvidenceSpan(doc_id="../../Patient/OTHER", text="x")

    def test_combining_marks_do_not_ground_the_whole_document(self):
        span = align_span("DOC", "Skutečný text.", "\u0301")
        self.assertFalse(span.grounded)

    def test_grade_without_an_event_finding_is_rejected(self):
        context = Finding(
            finding_id="F1",
            kind=FindingKind.CONTEXT,
            content="Kontext.",
            why="Kontext.",
            evidence=[EvidenceSpan(doc_id="DOC", text="x")],
        )
        with self.assertRaises(ValidationError):
            DocumentAnalysis(findings=[], assessment=Assessment(grade=CDGrade.IIIB, why="Bez zjištění."))
        with self.assertRaises(ValidationError):
            DocumentAnalysis(
                findings=[context],
                assessment=Assessment(grade=CDGrade.IIIB, why="Jen kontext."),
            )

    def test_grade_zero_cannot_contain_a_deviation(self):
        deviation = Finding(
            finding_id="F1",
            kind=FindingKind.DEVIATION,
            content="Odchylka.",
            why="Odchylka.",
            evidence=[EvidenceSpan(doc_id="DOC", text="x")],
        )
        with self.assertRaises(ValidationError):
            DocumentAnalysis(
                findings=[deviation],
                assessment=Assessment(grade=CDGrade.NONE, why="Bez komplikace."),
            )

    def test_resolve_analysis_overrides_the_model_day_offset(self):
        document = Document("DOC", "INP.Epikriza", 4, "Drenáž provedena v lokální anestézii.")
        model_output = analysis(quote=document.content, doc_id="DOC")
        for finding in model_output.findings:
            finding.day_offset = 99

        resolved = resolve_analysis([document], model_output)

        self.assertTrue(all(finding.day_offset == 4 for finding in resolved.findings))

    def test_chain_rejects_forward_and_self_targets(self):
        evidence = [EvidenceSpan(doc_id="DOC", text="x")]
        with self.assertRaises(ValidationError):
            DocumentAnalysis(
                findings=[
                    Finding(
                        finding_id="F1",
                        kind=FindingKind.DEVIATION,
                        content="A",
                        why="A",
                        evidence=evidence,
                        target_finding_ids=["F2"],
                    ),
                    Finding(
                        finding_id="F2",
                        kind=FindingKind.INTERVENTION,
                        content="B",
                        why="B",
                        evidence=evidence,
                    ),
                ],
                assessment=Assessment(grade=CDGrade.I, why="test"),
            )
        with self.assertRaises(ValidationError):
            DocumentAnalysis(
                findings=[
                    Finding(
                        finding_id="F1",
                        kind=FindingKind.DEVIATION,
                        content="A",
                        why="A",
                        evidence=evidence,
                        target_finding_ids=["F1"],
                    )
                ],
                assessment=Assessment(grade=CDGrade.I, why="test"),
            )

    def test_unresolved_grade_requires_candidates_and_missing_information(self):
        with self.assertRaises(ValidationError):
            Assessment(grade=None, why="Není jasné.")
        with self.assertRaises(ValidationError):
            Assessment(
                grade=None,
                candidate_grades=[CDGrade.IIIA, CDGrade.IIIB],
                why="Není jasné.",
            )

    def test_candidate_and_missing_information_values_are_clean(self):
        with self.assertRaises(ValidationError):
            Assessment(grade=CDGrade.I, candidate_grades=[CDGrade.I, CDGrade.I], why="x")
        with self.assertRaises(ValidationError):
            Assessment(grade=CDGrade.I, why="   ")

        assessment = Assessment(
            grade=None,
            candidate_grades=[CDGrade.IIIA, CDGrade.IIIB],
            why="x",
            missing_information=["  ", "anestezie", "anestezie"],
        )
        self.assertEqual(assessment.missing_information, ["anestezie"])

    def test_chain_allows_more_than_one_hop(self):
        evidence = [EvidenceSpan(doc_id="DOC", text="x")]
        result = DocumentAnalysis(
            findings=[
                Finding(
                    finding_id="F1",
                    kind=FindingKind.DEVIATION,
                    content="A",
                    why="A",
                    evidence=evidence,
                ),
                Finding(
                    finding_id="F2",
                    kind=FindingKind.INTERVENTION,
                    content="B",
                    why="B",
                    evidence=evidence,
                    target_finding_ids=["F1"],
                ),
                Finding(
                    finding_id="F3",
                    kind=FindingKind.CONTEXT,
                    content="C",
                    why="C",
                    evidence=evidence,
                    target_finding_ids=["F2"],
                ),
            ],
            assessment=Assessment(grade=CDGrade.I, why="test"),
        )

        self.assertEqual(result.findings[2].target_finding_ids, ["F2"])

    def test_context_can_float_without_target(self):
        result = analysis()
        self.assertEqual(result.findings[2].kind, FindingKind.CONTEXT)
        self.assertEqual(result.findings[2].target_finding_ids, [])


if __name__ == "__main__":
    unittest.main()
