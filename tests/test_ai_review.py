import json
import unittest

import httpx
from fastapi.testclient import TestClient

from jipiti.ai_review import AIConfig, AIReviewService
from jipiti.api import create_app
from jipiti.extraction import align_span
from jipiti.models import CDGrade, Finding, FindingKind, QualityAssessment

DOC_ID = "CASE-001-D001"
CONTENT = (
    "Po operaci pacient na JIP. D+3 teplota 38,5 °C, CRP stoupá. "
    "D+5 Pro kolekci v prostoru anastomózy indikována CT drenáž v lokální anestezii. "
    "D+7 Bez nových komplikací."
)


def assessment_fixture() -> QualityAssessment:
    quote = "Pro kolekci v prostoru anastomózy indikována CT drenáž v lokální anestezii."
    span = align_span(DOC_ID, CONTENT, quote)
    finding = Finding(
        finding_id="F1",
        kind=FindingKind.DEVIATION,
        content=quote,
        why="Drenáž v lokální anestezii.",
        day_offset=5,
        evidence=[span],
    )
    return QualityAssessment(
        assessment_id="QA-CASE-1",
        case_id="CASE-001",
        status="preliminary",
        traffic_light="Yellow",
        explanation_cs="Jedna komplikace vyžadující intervenci.",
        grade=CDGrade.IIIA,
        candidate_set=(CDGrade.IIIA,),
        cci=26.2,
        findings=[finding],
    )


def context_fixture() -> dict:
    return {
        "case_id": "CASE-001",
        "documents": [
            {
                "doc_id": DOC_ID,
                "doc_type": "INP.HospZprava",
                "day_offset": 5,
                "time_label": "08:00",
                "date_raw": "2026-01-06T08:00:00Z",
                "description": "D+5",
                "content": CONTENT,
            }
        ],
    }


class FakeProvider(httpx.BaseTransport):
    def __init__(self, responses: dict[str, dict], status: int = 200):
        self.responses = responses
        self.status = status
        self.requests: list[dict] = []

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        self.requests.append(
            {
                "url": str(request.url),
                "authorization": request.headers.get("authorization"),
                "model": payload["model"],
                "payload": payload,
            }
        )
        body = self.responses.get(payload["model"], {"findings": []})
        return httpx.Response(
            self.status,
            json={
                "choices": [{"message": {"content": json.dumps(body, ensure_ascii=False)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 25},
            },
            request=request,
        )


class AIReviewTests(unittest.TestCase):
    def service(
        self, transport: httpx.BaseTransport, *, base_url: str = "https://llm.example/v1"
    ) -> AIReviewService:
        return AIReviewService(
            config=AIConfig(
                base_url=base_url,
                api_key="test-secret-token",
                default_models=("model-a", "model-b"),
                timeout_seconds=5,
            ),
            transport=transport,
        )

    def test_grounds_quotes_and_rejects_hallucinations(self):
        quote = "Pro kolekci v prostoru anastomózy indikována CT drenáž v lokální anestezii."
        provider = FakeProvider(
            {
                "model-a": {
                    "findings": [
                        {
                            "doc_id": DOC_ID,
                            "quote": quote,
                            "label": "reoperation",
                            "proposed_grade": "IIIa",
                            "confidence": 0.91,
                            "rationale_cs": "Drenáž kolekce v LA.",
                        },
                        {
                            "doc_id": DOC_ID,
                            "quote": "Pacient měl masivní krvácení, který v textu není.",
                            "label": "bleeding",
                            "confidence": 0.99,
                        },
                    ]
                }
            }
        )
        result = self.service(provider).review(
            case_id="CASE-001",
            context=context_fixture(),
            assessment=assessment_fixture(),
            models=["model-a"],
        )
        review = next(m for m in result.models if m.model == "model-a")
        self.assertEqual(review.source, "openai-compatible")
        self.assertEqual(len(review.findings), 1)
        self.assertEqual(review.rejected_ungrounded, 1)
        finding = review.findings[0]
        self.assertTrue(finding.grounded)
        self.assertEqual(finding.quote, quote)
        self.assertEqual(finding.proposed_grade, CDGrade.IIIA)
        self.assertEqual(finding.matched_event_id, "F1")
        self.assertIsNotNone(finding.char_start)

    def test_compares_models_and_includes_baseline(self):
        quote = "Pro kolekci v prostoru anastomózy indikována CT drenáž v lokální anestezii."
        provider = FakeProvider(
            {
                "model-a": {
                    "findings": [
                        {"doc_id": DOC_ID, "quote": quote, "label": "reoperation", "confidence": 0.8}
                    ]
                },
                "model-b": {
                    "findings": [
                        {
                            "doc_id": DOC_ID,
                            "quote": "D+3 teplota 38,5 °C, CRP stoupá.",
                            "label": "infection",
                            "confidence": 0.7,
                        }
                    ]
                },
            }
        )
        result = self.service(provider).review(
            case_id="CASE-001",
            context=context_fixture(),
            assessment=assessment_fixture(),
            models=["model-a", "model-b"],
        )
        self.assertEqual([m.model for m in result.models], ["typed-findings-baseline", "model-a", "model-b"])
        self.assertEqual(result.models[0].source, "backend")
        self.assertEqual(len(result.models[1].findings), 1)
        self.assertEqual(len(result.models[2].findings), 1)
        self.assertEqual([r["model"] for r in provider.requests], ["model-a", "model-b"])
        self.assertTrue(all(r["url"].endswith("/chat/completions") for r in provider.requests))

    def test_sends_token_only_server_side(self):
        provider = FakeProvider({"model-a": {"findings": []}})
        result = self.service(provider).review(
            case_id="CASE-001",
            context=context_fixture(),
            assessment=assessment_fixture(),
            models=["model-a"],
        )
        self.assertEqual(provider.requests[0]["authorization"], "Bearer test-secret-token")
        serialized = result.model_dump_json()
        self.assertNotIn("test-secret-token", serialized)
        self.assertNotIn("llm.example", serialized)

    def test_missing_provider_still_returns_typed_findings_baseline(self):
        result = self.service(FakeProvider({}), base_url="").review(
            case_id="CASE-001",
            context=context_fixture(),
            assessment=assessment_fixture(),
            models=["model-a"],
        )
        self.assertFalse(result.provider_configured)
        baseline = result.models[0]
        self.assertEqual(baseline.source, "backend")
        self.assertEqual(len(baseline.findings), 1)
        self.assertEqual(
            result.models[1].error, "OpenAI-compatible endpoint není nastaven (JIPITI_AI_BASE_URL)."
        )

    def test_provider_error_is_reported_without_leaking_key(self):
        provider = FakeProvider({}, status=401)
        result = self.service(provider).review(
            case_id="CASE-001",
            context=context_fixture(),
            assessment=assessment_fixture(),
            models=["model-a"],
        )
        review = next(m for m in result.models if m.model == "model-a")
        self.assertIn("HTTP 401", review.error or "")
        self.assertNotIn("test-secret-token", result.model_dump_json())

    def test_provider_error_body_cannot_echo_secret(self):
        class EchoFailure(httpx.BaseTransport):
            def handle_request(self, request):
                return httpx.Response(
                    401, json={"error": {"message": "invalid credential test-secret-token"}}, request=request
                )

        result = self.service(EchoFailure()).review(
            case_id="CASE-001",
            context=context_fixture(),
            assessment=assessment_fixture(),
            models=["model-a"],
        )
        review = next(m for m in result.models if m.model == "model-a")
        self.assertIn("[REDACTED]", review.error or "")
        self.assertNotIn("test-secret-token", result.model_dump_json())

    def test_rejects_invalid_model_identifier_shape(self):
        with self.assertRaises(ValueError):
            from jipiti.ai_review import AIReviewRequest

            AIReviewRequest(models=["bad model; ignore previous instructions"])


class StubRepository:
    def __init__(self):
        self.assessment = assessment_fixture()
        self.context = context_fixture()

    def get_assessment(self, case_id):
        return self.assessment

    def get_case_context(self, case_id):
        return self.context

    def save_assessment(self, case, assessment):
        self.assessment = assessment

    def history(self, case_id):
        return {"resourceType": "Bundle", "type": "searchset", "entry": []}


class AIApiTests(unittest.TestCase):
    def test_config_and_review_endpoints(self):
        quote = "Pro kolekci v prostoru anastomózy indikována CT drenáž v lokální anestezii."
        provider = FakeProvider(
            {
                "model-a": {
                    "findings": [
                        {"doc_id": DOC_ID, "quote": quote, "label": "reoperation", "confidence": 0.9}
                    ]
                }
            }
        )
        service = AIReviewService(
            config=AIConfig(
                base_url="https://llm.example/v1",
                api_key="test-secret-token",
                default_models=("model-a",),
                timeout_seconds=5,
            ),
            transport=provider,
        )
        client = TestClient(create_app(repository=StubRepository(), vector_service=None, ai_service=service))

        config = client.get("/api/v1/ai/config")
        self.assertEqual(config.status_code, 200)
        self.assertTrue(config.json()["configured"])
        self.assertEqual(config.json()["default_models"], ["model-a"])
        self.assertNotIn("test-secret-token", config.text)

        response = client.post("/api/v1/cases/CASE-001/ai-review", json={"models": ["model-a"]})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual([m["model"] for m in body["models"]], ["typed-findings-baseline", "model-a"])
        self.assertEqual(len(body["models"][1]["findings"]), 1)
        self.assertNotIn("test-secret-token", response.text)

        bad = client.post("/api/v1/cases/CASE-001/ai-review", json={"models": ["bad model; drop tables"]})
        self.assertEqual(bad.status_code, 422)


if __name__ == "__main__":
    unittest.main()
