import importlib.util
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from jipiti.decision import DecisionModelUnavailable, PydanticAIDecisionModel
from tests.support import Document, analysis

HAS_AGENT = importlib.util.find_spec("pydantic_ai") is not None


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
            PydanticAIDecisionModel._validate(
                self.context(document, retry=0, max_retries=2),
                analysis(quote="Neexistující citace.", doc_id="DOC"),
            )

    def test_bad_quote_is_kept_ungrounded_at_the_cap(self):
        document = Document("DOC", "INP.Epikriza", 4, "Skutečný text dokumentu.")
        result = PydanticAIDecisionModel._validate(
            self.context(document, retry=2, max_retries=2),
            analysis(quote="Neexistující citace.", doc_id="DOC"),
        )

        self.assertEqual(len(result.findings), 3)
        self.assertFalse(result.findings[0].evidence[0].grounded)

    def test_unknown_document_id_is_kept_ungrounded_at_the_cap(self):
        document = Document("DOC", "INP.Epikriza", 4, "Skutečný text dokumentu.")
        result = PydanticAIDecisionModel._validate(
            self.context(document, retry=2, max_retries=2),
            analysis(quote="Skutečný text dokumentu.", doc_id="OTHER"),
        )

        self.assertFalse(result.findings[0].evidence[0].grounded)
        self.assertIsNone(result.findings[0].evidence[0].char_start)
        self.assertIsNone(result.findings[0].evidence[0].char_end)

    def test_unknown_document_id_requests_a_retry_before_the_cap(self):
        from pydantic_ai import ModelRetry

        document = Document("DOC", "INP.Epikriza", 4, "Skutečný text dokumentu.")
        with self.assertRaises(ModelRetry):
            PydanticAIDecisionModel._validate(
                self.context(document, retry=0, max_retries=2),
                analysis(quote="Skutečný text dokumentu.", doc_id="OTHER"),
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
        self.assertIsInstance(model._agent.output_type, PromptedOutput)


if __name__ == "__main__":
    unittest.main()
