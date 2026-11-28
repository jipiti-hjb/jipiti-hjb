import unittest

from jipiti.grading import cci, grade_event
from jipiti.models import CandidateEvent, Deviation, EvidenceSpan, Intervention


def candidate(intervention: Intervention) -> CandidateEvent:
    return CandidateEvent(
        event_id="CASE-EV-001",
        day_offset=4,
        deviation=Deviation(description="Intraabdominální kolekce"),
        interventions=[intervention],
        evidence=[EvidenceSpan(doc_id="DOC-1", text="Provedena CT drenáž.", char_start=0, char_end=22)],
    )


class DeterministicGradingTests(unittest.TestCase):
    def test_intrinsically_non_ga_procedure_is_grade_iiia(self):
        event = candidate(Intervention(description="CT drenáž", category="procedure", anesthesia="INTRINSIC"))
        result = grade_event(event)

        self.assertEqual(result.grade, "IIIa")
        self.assertEqual(result.candidate_set, ("IIIa",))
        self.assertIn("bez nutnosti CA", result.rule_reason)

    def test_cci_uses_slankamenac_weights(self):
        self.assertEqual(cci(["I"]), 8.7)
        self.assertEqual(cci(["IIIa"]), 26.2)
        self.assertEqual(cci([]), 0.0)
        self.assertEqual(cci(["V"]), 100.0)


if __name__ == "__main__":
    unittest.main()
