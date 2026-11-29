import unittest

from pydantic import ValidationError

from jipiti.extraction import EvidenceError, align_span, resolve_findings
from jipiti.models import (
    Assessment,
    CaseAnalysis,
    CDGrade,
    EvidenceSpan,
    Finding,
    FindingKind,
    FindingsOnly,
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

    def test_resolve_findings_fills_offsets_and_rejects_unknown_quote(self):
        document = Document("DOC", "INP.Epikriza", 4, "Drenáž provedena v lokální anestézii.")
        model_output = FindingsOnly(
            findings=[
                Finding(
                    finding_id="F1",
                    kind=FindingKind.DEVIATION,
                    content="Drenáž.",
                    why="Drenáž.",
                    day_offset=99,
                    evidence=[EvidenceSpan(doc_id="DOC", text=document.content)],
                )
            ]
        )
        resolved = resolve_findings([document], model_output)

        span = resolved.findings[0].evidence[0]
        self.assertTrue(span.grounded)
        self.assertEqual(span.char_start, 0)
        self.assertEqual(span.text, document.content)

        bad = FindingsOnly(
            findings=[
                Finding(
                    finding_id="F1",
                    kind=FindingKind.DEVIATION,
                    content="Neexistující.",
                    why="Neexistující.",
                    evidence=[EvidenceSpan(doc_id="DOC", text="Neexistující citace.")],
                )
            ]
        )
        with self.assertRaises(EvidenceError):
            resolve_findings([document], bad)

    def test_path_like_document_id_is_rejected(self):
        with self.assertRaises(ValidationError):
            EvidenceSpan(doc_id="../../Patient/OTHER", text="x")

    def test_combining_marks_do_not_ground_the_whole_document(self):
        span = align_span("DOC", "Skutečný text.", "\u0301")
        self.assertFalse(span.grounded)

    def test_case_analysis_requires_events_when_findings_imply_them(self):
        evidence = [EvidenceSpan(doc_id="DOC", text="x")]
        deviation = Finding(
            finding_id="F1",
            kind=FindingKind.DEVIATION,
            content="Odchylka.",
            why="Odchylka.",
            evidence=evidence,
        )
        intervention = Finding(
            finding_id="F2",
            kind=FindingKind.INTERVENTION,
            content="Intervence.",
            why="Intervence.",
            evidence=evidence,
            target_finding_ids=["F1"],
        )
        # Findings with a deviation/intervention pair must produce events.
        with self.assertRaises(ValidationError):
            CaseAnalysis(findings=[deviation, intervention], events=[])
        # Context-only findings produce no events.
        context_only = Finding(
            finding_id="F9",
            kind=FindingKind.CONTEXT,
            content="Kontext.",
            why="Kontext.",
            evidence=evidence,
        )
        result = CaseAnalysis(findings=[context_only], events=[])
        self.assertEqual(result.events, [])

    def test_resolve_findings_overrides_the_model_day_offset(self):
        document = Document("DOC", "INP.Epikriza", 4, "Drenáž provedena v lokální anestézii.")
        model_output = FindingsOnly(
            findings=[
                Finding(
                    finding_id="F1",
                    kind=FindingKind.DEVIATION,
                    content="Drenáž.",
                    why="Drenáž.",
                    day_offset=99,
                    evidence=[EvidenceSpan(doc_id="DOC", text=document.content)],
                )
            ]
        )
        resolved = resolve_findings([document], model_output)

        self.assertTrue(all(finding.day_offset == 4 for finding in resolved.findings))

    def test_chain_rejects_forward_and_self_targets(self):
        evidence = [EvidenceSpan(doc_id="DOC", text="x")]
        with self.assertRaises(ValidationError):
            FindingsOnly(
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
            )

        with self.assertRaises(ValidationError):
            FindingsOnly(
                findings=[
                    Finding(
                        finding_id="F1",
                        kind=FindingKind.DEVIATION,
                        content="A",
                        why="A",
                        evidence=evidence,
                        target_finding_ids=["F1"],
                    )
                ]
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
        result = FindingsOnly(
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
            ]
        )

        self.assertEqual(result.findings[2].target_finding_ids, ["F2"])

    def test_context_can_float_without_target(self):
        result = analysis()
        self.assertEqual(result.findings[2].kind, FindingKind.CONTEXT)
        self.assertEqual(result.findings[2].target_finding_ids, [])

    def test_independent_complications_assemble_as_separate_events(self):
        from jipiti.models import overall_grade
        from tests.support import multi_event_analysis

        result = multi_event_analysis()
        self.assertEqual(len(result.events), 2)
        self.assertEqual(overall_grade(result.events), CDGrade.IIIA)
        self.assertEqual(result.events[0].finding_ids, ["F1", "F2"])
        self.assertEqual(result.events[1].finding_ids, ["F3", "F4"])

    def test_cascade_links_collapse_into_one_event(self):
        result = analysis()
        self.assertEqual(len(result.events), 1)
        self.assertEqual(result.events[0].finding_ids, ["F1", "F2"])


if __name__ == "__main__":
    unittest.main()
