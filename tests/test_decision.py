import importlib.util
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jipiti.decision import DecisionModelUnavailable, PydanticAIDecisionModel
from jipiti.models import FindingsOnly
from tests.support import Document, analysis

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

    def test_adapter_uses_prompted_output_for_deepseek_compatibility(self):
        from pydantic_ai import PromptedOutput

        model = PydanticAIDecisionModel(
            model_name="test",
            base_url="https://example.com/v1",
            api_key="test",
        )
        self.assertIsInstance(model._extract_agent.output_type, PromptedOutput)
        self.assertIsInstance(model._classify_agent.output_type, PromptedOutput)


if __name__ == "__main__":
    unittest.main()
