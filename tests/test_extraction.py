from dataclasses import dataclass, field
import unittest

from jipiti.extraction import align_span, extract_dual_perspectives
from jipiti.grading import grade_event


@dataclass
class Document:
    doc_id: str
    typ_dokumentu: str
    day_offset: int
    content: str
    index: int = 0
    hour_offset: float = 0.0
    reason: str = ""
    note: str = ""
    retrieve_failed: bool = False
    is_duplicate: bool = False
    metadata: dict[str, str] = field(default_factory=dict)


class ExtractionTests(unittest.TestCase):
    def test_index_operation_and_antibiotic_prophylaxis_are_not_complications(self):
        docs = [
            Document("OP", "OPE.Protokol", 0, "Operace v celkové anestézii. Profylaxe ATB podána."),
            Document("WARD", "INP.Epikriza", 1, "Pacient bez potíží. Bez ATB, afebrilní."),
        ]
        result = extract_dual_perspectives(docs)

        self.assertEqual(result.full_events, [])
        self.assertTrue(result.passes_agree)

    def test_masked_pass_keeps_terminal_outcome_but_not_discharge_complication(self):
        docs = [
            Document("DISCHARGE", "INP.ZaverecnaZprava", 6, "PRŮBĚH HOSPITALIZACE: Provedena relaparotomie v celkové anestézii. Stav: pacient propuštěn."),
        ]
        result = extract_dual_perspectives(docs)

        self.assertEqual(len(result.full_events), 1)
        self.assertEqual(result.masked_events, [])
        self.assertFalse(result.passes_agree)

    def test_ambiguous_procedure_emits_candidate_set(self):
        docs = [Document("D4", "INP.Epikriza", 4, "Dnes provedena revize intraabdominální kolekce.")]
        result = extract_dual_perspectives(docs)
        graded = grade_event(result.full_events[0])

        self.assertEqual(graded.candidate_set, ("IIIa", "IIIb"))

    def test_span_alignment_maps_czech_whitespace_without_dropping_evidence(self):
        text = "První řádek.\r\nDrenáž\u00a0provedena\r\nv   lokální anestézii."
        quote = "Drenáž provedena v lokální anestézii."
        span = align_span("DOC", text, quote)

        self.assertTrue(span.grounded)
        self.assertEqual(text[span.char_start:span.char_end], "Drenáž\u00a0provedena\r\nv   lokální anestézii.")
        self.assertFalse(align_span("DOC", text, "Neexistující důkaz").grounded)


if __name__ == "__main__":
    unittest.main()
