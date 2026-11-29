import unittest

from fastapi.testclient import TestClient

from jipiti.systemone import answer_from_payload
from scripts.serve_laya import create_app


def _app(answer: dict, *, state_seen: list | None = None):
    def predict(state, questions):
        if state_seen is not None:
            state_seen.append((state, questions))
        return {"answers": {"grade": answer}, "routing": {"model": "multilingual"}}

    return TestClient(create_app(predict=predict))


class LayaShimTests(unittest.TestCase):
    def test_answers_are_forwarded_under_the_systemone_contract(self):
        seen: list = []
        client = _app(
            {
                "type": "choice",
                "choice": "IIIa",
                "confidence": 0.8,
                "probabilities": {"IIIa": 0.8, "IIIb": 0.2},
            },
            state_seen=seen,
        )

        response = client.post(
            "/v1/systemone",
            json={
                "model": "laya",
                "state": "D+5 revize v celkové anestezii",
                "questions": {
                    "grade": {
                        "type": "choice",
                        "instructions": "Urči stupeň.",
                        "criteria": {"IIIa": "bez CA", "IIIb": "v CA"},
                    }
                },
            },
        )

        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["model"], "laya")
        self.assertEqual(body["answers"]["grade"]["choice"], "IIIa")
        state, questions = seen[0]
        self.assertIn("celkové anestezii", state)
        self.assertEqual(questions["grade"]["type"], "choice")

    def test_the_backend_client_can_parse_the_shim_response(self):
        client = _app(
            {
                "type": "choice",
                "choice": "IIIb",
                "confidence": 0.9,
                "probabilities": {"IIIb": 0.9, "IIIa": 0.1},
            }
        )

        response = client.post(
            "/v1/systemone",
            json={
                "state": "x",
                "questions": {"grade": {"type": "choice", "instructions": "Urči stupeň."}},
            },
        )

        answer = answer_from_payload(response.json()["answers"]["grade"])
        self.assertEqual(answer.choice, "IIIb")
        self.assertAlmostEqual(answer.confidence, 0.9)

    def test_unknown_question_type_is_rejected_not_coerced(self):
        client = _app({"type": "choice", "probabilities": {"IIIb": 1.0}})

        response = client.post(
            "/v1/systemone",
            json={"state": "x", "questions": {"grade": {"type": "guess", "instructions": "Urči stupeň."}}},
        )

        self.assertEqual(response.status_code, 422)

    def test_predictor_failure_is_a_502_without_provider_text(self):
        def predict(state, questions):
            raise RuntimeError("secret model traceback")

        client = TestClient(create_app(predict=predict))
        response = client.post(
            "/v1/systemone",
            json={
                "state": "x",
                "questions": {"grade": {"type": "noul", "instructions": "Je to komplikace?"}},
            },
        )

        self.assertEqual(response.status_code, 502)
        self.assertNotIn("secret", response.text)


if __name__ == "__main__":
    unittest.main()
