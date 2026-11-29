import unittest

import httpx

from scripts.evaluate_cases import evaluate


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(base_url="http://api", transport=handler)


class EvaluateCasesTests(unittest.TestCase):
    def test_reads_traffic_light_not_a_triage_object(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={"case_id": "A", "grade": "IIIa", "traffic_light": "Red"},
            )

        with _client(httpx.MockTransport(handler)) as client:
            summary = evaluate(
                "http://api",
                ["A"],
                {"A": {"grade": "IIIa"}},
                client=client,
            )

        self.assertEqual(summary["correct"], 1)
        self.assertEqual(summary["traffic_light_distribution"]["Red"], 1)
        self.assertEqual(summary["mismatches"], [])

    def test_failed_request_counts_against_accuracy(self):
        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(500)

        with _client(httpx.MockTransport(handler)) as client:
            summary = evaluate(
                "http://api",
                ["A"],
                {"A": {"grade": "IIIa"}},
                client=client,
            )

        self.assertEqual(summary["total_cases"], 1)
        self.assertEqual(summary["correct"], 0)
        self.assertEqual(summary["accuracy_percent"], 0.0)
        self.assertEqual(len(summary["mismatches"]), 1)
        mismatch = summary["mismatches"][0]
        self.assertEqual(mismatch["traffic_light"], "Unknown")
        self.assertIn("error", mismatch)

    def test_unlabeled_cases_are_excluded_from_the_denominator(self):
        def handler(request: httpx.Request) -> httpx.Response:
            case_id = request.url.path.rsplit("/", 1)[-1]
            return httpx.Response(
                200,
                json={"case_id": case_id, "grade": "IIIa", "traffic_light": "Green"},
            )

        with _client(httpx.MockTransport(handler)) as client:
            summary = evaluate(
                "http://api",
                ["A", "B"],
                {"A": {"grade": "IIIa"}},
                client=client,
            )

        self.assertEqual(summary["total_cases"], 1)
        self.assertEqual(summary["unlabeled_cases"], 1)
        self.assertEqual(summary["accuracy_percent"], 100.0)


if __name__ == "__main__":
    unittest.main()
