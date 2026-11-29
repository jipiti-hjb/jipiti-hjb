import unittest

import httpx

from jipiti.models import CDGrade
from jipiti.systemone import (
    SystemOneAnswer,
    SystemOneClient,
    SystemOneError,
    answer_from_payload,
    assessment_from_choice,
    grade_question,
    merge_candidate_sets,
)


def _client(handler) -> httpx.Client:
    return httpx.Client(base_url="http://localhost", transport=httpx.MockTransport(handler))


class AnswerMappingTests(unittest.TestCase):
    def test_choice_becomes_the_grade_and_its_distribution_becomes_candidates(self):
        answer = SystemOneAnswer(
            choice="IIIb",
            probabilities={"IIIb": 0.71, "IIIa": 0.24, "II": 0.05},
            confidence=0.61,
        )

        assessment = assessment_from_choice(answer, label="test-head")

        self.assertEqual(assessment.grade, CDGrade.IIIB)
        self.assertEqual(assessment.candidate_grades, [CDGrade.IIIA, CDGrade.IIIB])
        self.assertIn("IIIb 0.71", assessment.why)
        self.assertNotIn("generated", assessment.why)
        # The distribution is structured data for the frontend, not only prose.
        decision = assessment.decision
        assert decision is not None
        self.assertEqual(decision.model_id, "test-head")
        self.assertEqual(decision.choice, CDGrade.IIIB)
        self.assertEqual(decision.probabilities["IIIa"], 0.24)

    def test_abstention_yields_no_grade_and_a_conformal_candidate_set(self):
        answer = SystemOneAnswer(
            probabilities={"IIIa": 0.42, "IIIb": 0.39, "II": 0.19},
            prediction_set=("IIIa", "IIIb"),
            abstained=True,
        )

        assessment = assessment_from_choice(answer, label="test-head")

        self.assertIsNone(assessment.grade)
        self.assertEqual(assessment.candidate_grades, [CDGrade.IIIA, CDGrade.IIIB])
        self.assertTrue(assessment.missing_information)

    def test_low_confidence_abstains_even_when_the_model_committed(self):
        answer = SystemOneAnswer(choice="II", probabilities={"II": 0.5, "IIIa": 0.5})

        assessment = assessment_from_choice(answer, label="test-head", min_confidence=0.9)

        self.assertIsNone(assessment.grade)
        self.assertEqual(assessment.candidate_grades, [CDGrade.II, CDGrade.IIIA])

    def test_answer_without_a_known_option_is_an_error_not_a_default_grade(self):
        with self.assertRaises(SystemOneError):
            assessment_from_choice(SystemOneAnswer(), label="test-head")

    def test_parsing_tolerates_servers_without_optional_fields(self):
        answer = answer_from_payload({"type": "choice", "choice": "II"})

        self.assertEqual(answer.choice, "II")
        self.assertEqual(answer.probabilities, {})
        self.assertFalse(answer.abstained)


class MergeTests(unittest.TestCase):
    def test_disagreement_widens_candidates_and_keeps_the_primary_grade(self):
        primary = assessment_from_choice(
            SystemOneAnswer(choice="IIIb", probabilities={"IIIb": 0.9}), label="llm"
        )
        secondary = assessment_from_choice(
            SystemOneAnswer(choice="IIIa", probabilities={"IIIa": 0.8}), label="head"
        )

        merged = merge_candidate_sets(primary, secondary)

        self.assertEqual(merged.grade, CDGrade.IIIB)
        self.assertEqual(merged.candidate_grades, [CDGrade.IIIA, CDGrade.IIIB])
        self.assertIn("head", merged.why)


class ClientContractTests(unittest.TestCase):
    def test_client_sends_state_and_typed_question_to_v1_systemone(self):
        captured = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["path"] = request.url.path
            captured["body"] = request.read().decode()
            captured["auth"] = request.headers.get("Authorization")
            return httpx.Response(
                200,
                json={
                    "model": "laya",
                    "answers": {
                        "grade": {
                            "type": "choice",
                            "choice": "IIIa",
                            "confidence": 0.7,
                            "probabilities": {"IIIa": 0.7, "IIIb": 0.3},
                        }
                    },
                },
            )

        client = SystemOneClient(
            base_url="http://localhost",
            model_id="laya",
            api_key="secret",
            client=_client(handler),
        )
        answers = client.predict("state", grade_question())

        self.assertEqual(captured["path"], "/v1/systemone")
        self.assertEqual(captured["auth"], "Bearer secret")
        self.assertIn('"questions"', captured["body"])
        self.assertIn("IIIb", captured["body"])
        self.assertEqual(answers["grade"].choice, "IIIa")

    def test_remote_plain_http_is_rejected_before_any_clinical_text_is_sent(self):
        from jipiti.systemone import SystemOneUnavailable

        with self.assertRaises(SystemOneUnavailable):
            SystemOneClient(base_url="http://gateway.example", model_id="laya")

    def test_plain_http_is_allowed_only_when_explicitly_declared(self):
        client = SystemOneClient(
            base_url="http://decision.internal:8100",
            model_id="laya",
            allow_plain_http=True,
        )

        self.assertEqual(client.base_url, "http://decision.internal:8100")

    def test_the_head_is_told_the_same_exclusions_as_the_llm(self):
        from jipiti.grading import render_grade_exclusions

        question = grade_question()["grade"]

        self.assertIn(render_grade_exclusions(), question["instructions"])

    def test_a_prediction_set_wins_over_alpha(self):
        answer = SystemOneAnswer(
            probabilities={"IIIb": 0.9, "II": 0.09, "IIIa": 0.01},
            prediction_set=("IIIa", "IIIb"),
        )

        assessment = assessment_from_choice(answer, label="test-head", alpha=0.5)

        # Re-thresholding a conformal set would discard it, so alpha does not apply here.
        self.assertEqual(assessment.candidate_grades, [CDGrade.IIIA, CDGrade.IIIB])

    def test_transport_failure_is_a_head_error_not_an_unhandled_exception(self):
        def handler(_request):
            raise httpx.ConnectError("connection refused")

        client = SystemOneClient(base_url="http://localhost", model_id="laya", client=_client(handler))

        with self.assertRaises(SystemOneError):
            client.predict("state", grade_question())

    def test_failed_request_raises_rather_than_returning_a_default(self):
        client = SystemOneClient(
            base_url="http://localhost",
            model_id="laya",
            client=_client(lambda _request: httpx.Response(500)),
        )

        with self.assertRaises(SystemOneError):
            client.predict("state", grade_question())


if __name__ == "__main__":
    unittest.main()
