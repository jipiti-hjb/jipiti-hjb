import importlib.util
import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jipiti.decision import (
    DecisionModelUnavailable,
    PydanticAIDecisionModel,
    endpoint_origin,
    event_context_findings,
    render_event_payload,
)
from jipiti.models import Assessment, CDGrade, EventAssessment, FindingsOnly
from tests.support import Document, analysis, findings

HAS_AGENT = importlib.util.find_spec("pydantic_ai") is not None


def findings_only(quote: str, doc_id: str) -> FindingsOnly:
    return FindingsOnly(findings=analysis(quote=quote, doc_id=doc_id).findings)


@unittest.skipUnless(HAS_AGENT, "pydantic-ai is not installed")
class DecisionModelValidatorTests(unittest.TestCase):
    @staticmethod
    def context(document, retry, max_retries):
        return SimpleNamespace(
            deps=SimpleNamespace(documents=(document,)),
            retry=retry,
            max_retries=max_retries,
        )

    def test_bad_quote_requests_a_retry_before_the_cap(self):
        from pydantic_ai import ModelRetry

        document = Document("DOC", "INP.Epikriza", 4, "Skutečný text dokumentu.")
        with self.assertRaises(ModelRetry):
            PydanticAIDecisionModel._validate_findings(
                self.context(document, retry=0, max_retries=2),
                findings_only("Neexistující citace.", "DOC"),
            )

    def test_bad_quote_is_kept_ungrounded_at_the_cap(self):
        document = Document("DOC", "INP.Epikriza", 4, "Skutečný text dokumentu.")
        result = PydanticAIDecisionModel._validate_findings(
            self.context(document, retry=2, max_retries=2),
            findings_only("Neexistující citace.", "DOC"),
        )

        self.assertEqual(len(result.findings), 3)
        self.assertFalse(result.findings[0].evidence[0].grounded)

    def test_unknown_document_id_is_kept_ungrounded_at_the_cap(self):
        document = Document("DOC", "INP.Epikriza", 4, "Skutečný text dokumentu.")
        result = PydanticAIDecisionModel._validate_findings(
            self.context(document, retry=2, max_retries=2),
            findings_only("Skutečný text dokumentu.", "OTHER"),
        )

        self.assertFalse(result.findings[0].evidence[0].grounded)
        self.assertIsNone(result.findings[0].evidence[0].char_start)
        self.assertIsNone(result.findings[0].evidence[0].char_end)

    def test_unknown_document_id_requests_a_retry_before_the_cap(self):
        from pydantic_ai import ModelRetry

        document = Document("DOC", "INP.Epikriza", 4, "Skutečný text dokumentu.")
        with self.assertRaises(ModelRetry):
            PydanticAIDecisionModel._validate_findings(
                self.context(document, retry=0, max_retries=2),
                findings_only("Skutečný text dokumentu.", "OTHER"),
            )

    def test_remote_plain_http_provider_is_rejected(self):
        with (
            patch.dict(
                os.environ,
                {"JIPITI_AGENT_BASE": "http://example.com/v1", "JIPITI_AGENT_KEY": "test"},
                clear=True,
            ),
            self.assertRaises(DecisionModelUnavailable),
        ):
            PydanticAIDecisionModel.from_env()

    def test_structured_output_mode_matches_the_provider(self):
        from pydantic_ai import PromptedOutput

        from jipiti.models import Assessment

        native = PydanticAIDecisionModel(model_name="test", base_url="https://example.com/v1", api_key="test")
        prompted = PydanticAIDecisionModel(
            model_name="test",
            base_url="https://example.com/v1",
            api_key="test",
            structured_output="prompted",
        )

        # vLLM/LiteLLM gateways reject the extra system message PromptedOutput adds.
        self.assertIs(native._extract_agent.output_type, FindingsOnly)
        self.assertIs(native._classify_agent.output_type, Assessment)
        self.assertIsInstance(prompted._extract_agent.output_type, PromptedOutput)
        self.assertIsInstance(prompted._classify_agent.output_type, PromptedOutput)
        self.assertEqual(prompted.descriptor.structured_output, "prompted")

    def test_unknown_output_mode_is_rejected(self):
        with (
            patch.dict(
                os.environ,
                {
                    "JIPITI_AGENT_BASE": "https://example.com/v1",
                    "JIPITI_AGENT_KEY": "test",
                    "JIPITI_AGENT_OUTPUT": "promtped",
                },
                clear=True,
            ),
            self.assertRaises(DecisionModelUnavailable),
        ):
            PydanticAIDecisionModel.from_env()

    def test_descriptor_records_the_model_without_credentials(self):
        model = PydanticAIDecisionModel(
            model_name="qwen3-32b",
            base_url="https://user:secret@gateway.local:8443/v1/chat",
            api_key="super-secret",
        )

        descriptor = model.descriptor

        self.assertEqual(descriptor.model_id, "qwen3-32b")
        self.assertEqual(descriptor.endpoint, "https://gateway.local:8443")
        self.assertTrue(descriptor.prompt_fingerprint)
        self.assertNotIn("secret", descriptor.endpoint)

    def test_endpoint_origin_drops_path_query_and_userinfo(self):
        self.assertEqual(endpoint_origin("https://h.example/v1?k=1"), "https://h.example")
        self.assertEqual(endpoint_origin("http://[::1]:8000/v1"), "http://[::1]:8000")
        self.assertEqual(endpoint_origin("not a url"), "")


class EventPayloadTests(unittest.TestCase):
    """The mapping step must see context, or 'anesthesia: general' never reaches the grader."""

    @staticmethod
    def event(*finding_ids: str) -> EventAssessment:
        return EventAssessment(
            event_id="E1",
            finding_ids=list(finding_ids),
            assessment=Assessment(
                grade=None, candidate_grades=[CDGrade.I], why="x", missing_information=["y"]
            ),
        )

    def test_context_attached_to_the_event_is_included(self):
        fixture = findings()
        fixture[2] = fixture[2].model_copy(update={"target_finding_ids": ["F2"]})

        context = event_context_findings(fixture, self.event("F1", "F2"))

        self.assertEqual([finding.finding_id for finding in context], ["F3"])

    def test_floating_context_is_included(self):
        context = event_context_findings(findings(), self.event("F1", "F2"))

        self.assertEqual([finding.finding_id for finding in context], ["F3"])

    def test_context_attached_to_another_event_is_withheld(self):
        fixture = findings()
        fixture.append(fixture[2].model_copy(update={"finding_id": "F4", "target_finding_ids": ["F9"]}))

        context = event_context_findings(fixture, self.event("F1", "F2"))

        self.assertEqual([finding.finding_id for finding in context], ["F3"])

    def test_payload_carries_the_chain_then_the_context(self):
        fixture = findings()
        payload = json.loads(render_event_payload(fixture[:2], [fixture[2]]))

        self.assertEqual([item["finding_id"] for item in payload], ["F1", "F2", "F3"])
        self.assertEqual(payload[2]["kind"], "context")
        self.assertEqual(payload[0]["evidence"][0]["quote"], "Revize v CA.")


class GradeRubricTests(unittest.TestCase):
    def test_every_grade_has_a_criterion(self):
        from jipiti.grading import GRADE_CRITERIA
        from jipiti.models import CDGrade

        self.assertEqual(set(GRADE_CRITERIA), set(CDGrade))
        self.assertTrue(all(text.strip() for text in GRADE_CRITERIA.values()))

    def test_classifier_prompt_is_built_from_the_shared_rubric(self):
        from jipiti.decision import CLASSIFY_INSTRUCTIONS
        from jipiti.grading import render_grade_exclusions, render_grade_rubric

        self.assertIn(render_grade_rubric(), CLASSIFY_INSTRUCTIONS)
        self.assertIn(render_grade_exclusions(), CLASSIFY_INSTRUCTIONS)


class _StubAgent:
    def __init__(self, output):
        self._output = output

    def run_sync(self, prompt, **_kwargs):
        return SimpleNamespace(output=self._output)


class _StubHead:
    model_id = "laya-test"

    def __init__(self, verdict=None, error: Exception | None = None):
        self._verdict = verdict
        self._error = error

    def grade(self, payload):
        if self._error is not None:
            raise self._error
        return self._verdict


@unittest.skipUnless(HAS_AGENT, "pydantic-ai is not installed")
class DecisionHeadWiringTests(unittest.TestCase):
    def _model(self, head=None):
        model = PydanticAIDecisionModel(
            model_name="llm", base_url="https://example.com/v1", api_key="k", decision_head=head
        )
        model._extract_agent = _StubAgent(FindingsOnly(findings=analysis().findings))
        model._classify_agent = _StubAgent(
            Assessment(grade=CDGrade.IIIB, candidate_grades=[CDGrade.IIIB], why="llm why")
        )
        return model

    def test_disagreement_widens_the_candidate_set_and_is_recorded_in_provenance(self):
        head = _StubHead(Assessment(grade=CDGrade.IIIA, candidate_grades=[CDGrade.IIIA], why="head why"))

        model = self._model(head)
        result = model.analyze([Document("CASE-DOC-001", "INP.Epikriza", 4, "Revize v CA.")])

        verdict = result.events[0].assessment
        self.assertEqual(verdict.grade, CDGrade.IIIB)
        self.assertEqual(verdict.candidate_grades, [CDGrade.IIIA, CDGrade.IIIB])
        self.assertIn("head why", verdict.why)
        self.assertEqual(model.descriptor.decision_model_id, "laya-test")

    def test_the_classifier_schema_cannot_ask_for_a_decision_verdict(self):
        from jipiti.models import Assessment

        self.assertNotIn("decision", Assessment.model_json_schema()["properties"])

    def test_a_verdict_written_by_the_llm_is_discarded(self):
        from jipiti.models import DecisionVerdict

        model = self._model(None)
        model._classify_agent = _StubAgent(
            Assessment(
                grade=CDGrade.IIIB,
                candidate_grades=[CDGrade.IIIB],
                why="llm why",
                decision=DecisionVerdict(model_id="llm-impostor", choice=CDGrade.IIIB),
            )
        )

        result = model.analyze([Document("CASE-DOC-001", "INP.Epikriza", 4, "Revize v CA.")])

        self.assertIsNone(result.events[0].assessment.decision)

    def test_head_failure_fails_closed_instead_of_dropping_the_second_opinion(self):
        from jipiti.decision import DecisionModelError
        from jipiti.systemone import SystemOneError

        model = self._model(_StubHead(error=SystemOneError("down")))

        with self.assertRaises(DecisionModelError):
            model.analyze([Document("CASE-DOC-001", "INP.Epikriza", 4, "Revize v CA.")])


if __name__ == "__main__":
    unittest.main()
