import unittest

import httpx

from scripts.evaluate_events import LabelError, evaluate

DOC = "Dnes provedena revize v celkové anestezii. Pacient po výkonu stabilní."
QUOTE = "revize v celkové anestezii"
START = DOC.find(QUOTE)


def _handler(assessment: dict, context: dict | None = None):
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/context"):
            return httpx.Response(
                200,
                json=context or {"case_id": "A", "documents": [{"doc_id": "DOC-1", "content": DOC}]},
            )
        return httpx.Response(200, json=assessment)

    return handle


def _client(handler) -> httpx.Client:
    return httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler))


def _predicted_event(grade: str | None, candidates: list[str] | None = None) -> dict:
    return {
        "findings": [
            {
                "finding_id": "F7",
                "kind": "intervention",
                "evidence": [
                    {"doc_id": "DOC-1", "text": QUOTE, "char_start": START, "char_end": START + len(QUOTE)}
                ],
            }
        ],
        "events": [
            {
                "event_id": "E9",
                "finding_ids": ["F7"],
                "assessment": {
                    "grade": grade,
                    "candidate_grades": candidates or ([grade] if grade else []),
                    "why": "test",
                    "missing_information": [] if grade else ["chybí anestezie"],
                },
            }
        ],
        "grade": grade,
    }


def _truth(grade: str) -> dict:
    return {
        "A": [
            {
                "event": "leak",
                "grade": grade,
                "evidence": [{"doc_id": "DOC-1", "quote": QUOTE}],
            }
        ]
    }


class EventEvaluationTests(unittest.TestCase):
    def test_events_match_on_document_spans_not_model_ids(self):
        with _client(_handler(_predicted_event("IIIb"))) as client:
            summary = evaluate("http://api", ["A"], _truth("IIIb"), client=client)

        self.assertEqual(summary["matched_events"], 1)
        self.assertEqual(summary["correct_grades"], 1)
        self.assertEqual(summary["grade_accuracy_percent"], 100.0)
        self.assertEqual(summary["mismatches"], [])

    def test_labelled_event_without_overlap_is_a_recall_failure(self):
        assessment = _predicted_event("IIIb")
        assessment["findings"][0]["evidence"][0].update({"char_start": 0, "char_end": 5})
        with _client(_handler(assessment)) as client:
            summary = evaluate("http://api", ["A"], _truth("IIIb"), client=client)

        self.assertEqual(summary["matched_events"], 0)
        self.assertEqual(summary["event_recall_percent"], 0.0)
        self.assertEqual(summary["missed_events"][0]["event"], "leak")
        self.assertEqual(summary["spurious_events"][0]["event_id"], "E9")
        self.assertEqual(summary["graded_events"], 0)

    def test_under_call_below_escalation_is_dangerous(self):
        with _client(_handler(_predicted_event("I"))) as client:
            summary = evaluate("http://api", ["A"], _truth("IIIb"), client=client)

        self.assertEqual(summary["undercalls"], 1)
        self.assertEqual(summary["dangerous_undercalls"], 1)
        self.assertEqual(summary["correct_grades"], 0)
        # I is rank 1, IIIb is rank 4.
        self.assertEqual(summary["mean_grade_distance"], 3.0)

    def test_abstained_grade_is_counted_as_candidate_coverage_not_accuracy(self):
        with _client(_handler(_predicted_event(None, ["IIIa", "IIIb"]))) as client:
            summary = evaluate("http://api", ["A"], _truth("IIIb"), client=client)

        self.assertEqual(summary["abstained_events"], 1)
        self.assertEqual(summary["graded_events"], 0)
        self.assertEqual(summary["candidate_coverage_percent"], 100.0)
        self.assertEqual(summary["mismatches"], [])

    def test_adjudicated_no_complication_makes_predicted_events_spurious(self):
        with _client(_handler(_predicted_event("II"))) as client:
            summary = evaluate("http://api", ["A"], {"A": []}, client=client)

        self.assertEqual(summary["labeled_cases"], 1)
        self.assertEqual(summary["gold_events"], 0)
        self.assertEqual(summary["event_precision_percent"], 0.0)
        self.assertEqual(summary["case_accuracy_percent"], 0.0)

    def test_unresolvable_label_quote_fails_loudly(self):
        truth = {
            "A": [
                {
                    "event": "leak",
                    "grade": "IIIb",
                    "evidence": [{"doc_id": "DOC-1", "quote": "text, který v dokumentu není"}],
                }
            ]
        }
        with _client(_handler(_predicted_event("IIIb"))) as client, self.assertRaises(LabelError):
            evaluate("http://api", ["A"], truth, client=client)


if __name__ == "__main__":
    unittest.main()
