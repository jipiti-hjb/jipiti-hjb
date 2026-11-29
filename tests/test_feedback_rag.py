"""Tests for FeedbackRagService, Stage 2 RAG injection, API feedback loop, and FHIR backfill."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import patch

from fastapi.testclient import TestClient

from jipiti.api import _default_feedback_rag_service, create_app
from jipiti.decision import CLASSIFY_INSTRUCTIONS, PydanticAIDecisionModel
from jipiti.events import assemble_events
from jipiti.feedback_rag import FeedbackRagService, event_passage, load_split_tags
from jipiti.feedback_store import InMemoryFeedbackRagStore
from jipiti.models import (
    Assessment,
    CaseAnalysis,
    CDGrade,
    EventAssessment,
    EventReviewDecision,
    EvidenceSpan,
    Finding,
    FindingKind,
    FindingsOnly,
    ModelProvenance,
    QualityAssessment,
    RagPrecedent,
)
from jipiti.service import AssessmentService, ClinicianSignOff, EventReviewInput, revise_assessment
from jipiti.store import InMemoryFhirRepository
from tests.support import Document, case, draft, findings, multi_event_analysis

HAS_AGENT = importlib.util.find_spec("pydantic_ai") is not None


class _KeywordEmbedder:
    """Deterministic 8-dim keyword embedder for offline RAG tests."""

    KEYWORDS = (
        "kolekce",
        "revize",
        "píštěl",
        "drenáž",
        "krvácení",
        "transfuze",
        "infekce",
        "bez komplikací",
    )

    def _embed(self, text: str) -> list[float]:
        lower = text.lower()
        vec = [1.0 if kw in lower else 0.0 for kw in self.KEYWORDS]
        if not any(vec):
            vec[-1] = 1.0
        return vec

    def embed_passage(self, text: str) -> list[float]:
        return self._embed(text)

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)


class _RagAwareFakeModel:
    """Fake two-stage model that queries FeedbackRagService and records Stage 2 inputs."""

    descriptor = ModelProvenance(
        model_id="rag-fake",
        structured_output="native",
        prompt_fingerprint="test-prompt-rag",
        endpoint="https://fhir.test",
        provider="fake",
    )

    def __init__(self, rag_retriever: FeedbackRagService, *, grade: CDGrade = CDGrade.IIIB) -> None:
        self.rag_retriever = rag_retriever
        self.grade = grade
        self.captured_calls: list[dict[str, Any]] = []

    def analyze(self, documents: Any, *, case_id: str | None = None) -> CaseAnalysis:
        doc = documents[0]
        quote = doc.content[:40]
        extracted = findings(quote=quote, doc_id=doc.doc_id)
        events = assemble_events(extracted)
        precedents: list[RagPrecedent] = []
        assessed: list[EventAssessment] = []
        for event in events:
            found = self.rag_retriever.retrieve_for_event(
                extracted,
                event.finding_ids,
                exclude_case_id=case_id,
            )
            self.captured_calls.append({"case_id": case_id, "event_id": event.event_id, "precedents": found})
            precedents.extend(found)
            assessed.append(
                EventAssessment(
                    event_id=event.event_id,
                    finding_ids=event.finding_ids,
                    assessment=Assessment(
                        grade=self.grade,
                        why="Klasifikováno s využitím kontextu.",
                    ),
                )
            )
        return CaseAnalysis(findings=extracted, events=assessed, rag_precedents=precedents)


class EventPassageTests(unittest.TestCase):
    def test_selects_event_and_relevant_context_in_deterministic_order(self) -> None:
        span = [EvidenceSpan(doc_id="D1", text="quote", char_start=0, char_end=5)]
        all_findings = [
            Finding(
                finding_id="F1",
                kind=FindingKind.DEVIATION,
                content="Pooperační kolekce",
                why="Odchylka",
                day_offset=5,
                evidence=span,
            ),
            Finding(
                finding_id="F2",
                kind=FindingKind.INTERVENTION,
                content="Drenáž kolekce",
                why="Intervence",
                day_offset=3,
                evidence=span,
                target_finding_ids=["F1"],
            ),
            Finding(
                finding_id="F3",
                kind=FindingKind.CONTEXT,
                content="Volný kontext",
                why="Kontext pacienta",
                day_offset=None,
                evidence=span,
            ),
            Finding(
                finding_id="F4",
                kind=FindingKind.DEVIATION,
                content="Jiná komplikace",
                why="Nezávislá událost",
                day_offset=2,
                evidence=span,
            ),
            Finding(
                finding_id="F5",
                kind=FindingKind.CONTEXT,
                content="Kontext pro jinou událost",
                why="Navazuje na F4",
                day_offset=2,
                evidence=span,
                target_finding_ids=["F4"],
            ),
            Finding(
                finding_id="F6",
                kind=FindingKind.CONTEXT,
                content="Kontext pro F1",
                why="Upřesnění kolekce",
                day_offset=4,
                evidence=span,
                target_finding_ids=["F1"],
            ),
        ]

        passage = event_passage(all_findings, ["F1", "F2"])
        lines = passage.splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[0].startswith("[intervention D+3] Drenáž kolekce"))
        self.assertTrue(lines[1].startswith("[context D+4] Kontext pro F1"))
        self.assertTrue(lines[2].startswith("[deviation D+5] Pooperační kolekce"))
        self.assertTrue(lines[3].startswith("[context] Volný kontext"))
        self.assertNotIn("Jiná komplikace", passage)
        self.assertNotIn("Kontext pro jinou událost", passage)


class FeedbackRagServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryFeedbackRagStore(dim=8)
        self.embedder = _KeywordEmbedder()
        self.rag = FeedbackRagService(embedder=self.embedder, store=self.store)

    def test_index_approval_sets_agreed_true(self) -> None:
        previous = draft()
        signoff = ClinicianSignOff(
            action="select",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.IIIB,
            comment_cs="Souhlasím s IIIb.",
            event_reviews=[EventReviewInput(event_id="E1", decision=EventReviewDecision.CONFIRMED)],
        )
        revised = revise_assessment(previous, signoff)

        count = self.rag.index_signoff(previous, revised, signoff)
        self.assertEqual(count, 1)
        items = self.rag.list_feedback()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["precedent_id"], "CASE-001:E1")
        self.assertEqual(items[0]["decision"], "confirmed")
        self.assertEqual(items[0]["ai_grade"], "IIIb")
        self.assertEqual(items[0]["clinician_grade"], "IIIb")
        self.assertTrue(items[0]["agreed"])
        self.assertEqual(items[0]["clinician_comment"], "Souhlasím s IIIb.")

    def test_index_disagreement_override_and_dismissed_multi_event(self) -> None:
        multi = multi_event_analysis(first_grade=CDGrade.IIIA, second_grade=CDGrade.I)
        previous = QualityAssessment(
            assessment_id="CASE-MULTI-qa-v1-preliminary",
            case_id="CASE-MULTI",
            version=1,
            status="preliminary",
            traffic_light="Red",
            explanation_cs="Více událostí.",
            grade=CDGrade.IIIA,
            candidate_set=(CDGrade.IIIA,),
            cci=27.6,
            findings=multi.findings,
            events=multi.events,
            why="E1 a E2",
        )
        signoff = ClinicianSignOff(
            action="correct",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.IIIB,
            comment_cs="E1 v CA, E2 zamítnuto.",
            event_reviews=[
                EventReviewInput(
                    event_id="E1",
                    decision=EventReviewDecision.CONFIRMED,
                    grade=CDGrade.IIIB,
                    comment="Výkon proběhl v CA.",
                ),
                EventReviewInput(
                    event_id="E2",
                    decision=EventReviewDecision.DISMISSED,
                    comment="Rutinní péče, nikoli komplikace.",
                ),
            ],
        )
        revised = revise_assessment(previous, signoff)

        count = self.rag.index_signoff(previous, revised, signoff)
        self.assertEqual(count, 2)
        by_id = {item["precedent_id"]: item for item in self.rag.list_feedback()}

        self.assertEqual(by_id["CASE-MULTI:E1"]["decision"], "confirmed")
        self.assertEqual(by_id["CASE-MULTI:E1"]["ai_grade"], "IIIa")
        self.assertEqual(by_id["CASE-MULTI:E1"]["clinician_grade"], "IIIb")
        self.assertFalse(by_id["CASE-MULTI:E1"]["agreed"])
        self.assertEqual(by_id["CASE-MULTI:E1"]["clinician_comment"], "Výkon proběhl v CA.")

        self.assertEqual(by_id["CASE-MULTI:E2"]["decision"], "dismissed")
        self.assertEqual(by_id["CASE-MULTI:E2"]["ai_grade"], "I")
        self.assertEqual(by_id["CASE-MULTI:E2"]["clinician_grade"], "0")
        self.assertFalse(by_id["CASE-MULTI:E2"]["agreed"])
        self.assertEqual(by_id["CASE-MULTI:E2"]["clinician_comment"], "Rutinní péče, nikoli komplikace.")

    def test_index_zero_event_grade_zero_fallback(self) -> None:
        previous = QualityAssessment(
            assessment_id="CASE-ZERO-qa-v1-preliminary",
            case_id="CASE-ZERO",
            version=1,
            status="preliminary",
            traffic_light="Red",
            explanation_cs="Bez pooperační komplikace.",
            grade=CDGrade.NONE,
            candidate_set=(CDGrade.NONE,),
            cci=0.0,
            findings=[],
            events=[],
            why="Bez pooperační komplikace.",
        )
        signoff = ClinicianSignOff(
            action="select",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.NONE,
            comment_cs="Potvrzen bezkomplikační průběh.",
        )
        revised = revise_assessment(previous, signoff)

        count = self.rag.index_signoff(previous, revised, signoff)
        self.assertEqual(count, 1)
        items = self.rag.list_feedback()
        self.assertEqual(items[0]["precedent_id"], "CASE-ZERO:CASE")
        self.assertEqual(items[0]["event_id"], "CASE")
        self.assertEqual(items[0]["decision"], "case_select")
        self.assertEqual(items[0]["clinician_grade"], "0")
        self.assertTrue(items[0]["agreed"])

    def test_index_amendment_reconstructs_events_and_records_needs_information(self) -> None:
        initial = draft()
        first_signoff = ClinicianSignOff(
            action="select",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.IIIB,
            comment_cs="Prvotní schválení.",
        )
        final_v2 = revise_assessment(initial, first_signoff)
        self.assertEqual(final_v2.events, [])

        amend_signoff = ClinicianSignOff(
            action="amend",
            practitioner="Practitioner/chief",
            grade=CDGrade.IIIA,
            comment_cs="Doplněna dokumentace, chybí anesteziologický záznam.",
        )
        amended_v3 = revise_assessment(final_v2, amend_signoff)
        count = self.rag.index_signoff(final_v2, amended_v3, amend_signoff)
        self.assertEqual(count, 1)
        items = self.rag.list_feedback()
        self.assertEqual(items[0]["precedent_id"], "CASE-001:E1")
        self.assertEqual(items[0]["decision"], "case_correct")
        self.assertEqual(items[0]["ai_grade"], "")
        self.assertEqual(items[0]["clinician_grade"], "IIIa")
        self.assertFalse(items[0]["agreed"])

    def test_index_needs_information_review_sets_agreed_false(self) -> None:
        previous = draft()
        signoff = ClinicianSignOff(
            action="select",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.IIIB,
            comment_cs="Čeká na doplnění.",
            event_reviews=[
                EventReviewInput(
                    event_id="E1",
                    decision=EventReviewDecision.NEEDS_INFORMATION,
                    comment="Chybí operační protokol.",
                )
            ],
        )
        revised = revise_assessment(previous, signoff)
        self.rag.index_signoff(previous, revised, signoff)
        item = self.rag.list_feedback()[0]
        self.assertEqual(item["decision"], "needs_information")
        self.assertEqual(item["clinician_grade"], "")
        self.assertEqual(item["clinician_comment"], "Chybí operační protokol.")
        self.assertFalse(item["agreed"])

    def test_multi_event_unreviewed_correct_skips_instead_of_fabricating_agreement(self) -> None:
        multi = multi_event_analysis(first_grade=CDGrade.IIIA, second_grade=CDGrade.I)
        previous = QualityAssessment(
            assessment_id="CASE-M2-qa-v1-preliminary",
            case_id="CASE-M2",
            version=1,
            status="preliminary",
            traffic_light="Red",
            explanation_cs="Dvě události.",
            grade=CDGrade.IIIA,
            candidate_set=(CDGrade.IIIA,),
            cci=27.6,
            findings=multi.findings,
            events=multi.events,
            why="E1 a E2",
        )
        signoff = ClinicianSignOff(
            action="correct",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.IIIB,
            comment_cs="Korekce celkového stupně bez per-event komentáře.",
        )
        revised = revise_assessment(previous, signoff)
        indexed = self.rag.index_signoff(previous, revised, signoff)
        self.assertEqual(indexed, 0)
        self.assertEqual(self.rag.count(), 0)

    def test_multi_event_unresolved_confirmed_and_needs_info_do_not_corrupt_grade_or_agreed(self) -> None:
        multi = multi_event_analysis(first_grade=CDGrade.IIIB, second_grade=CDGrade.I)
        unresolved_e1 = EventAssessment(
            event_id="E1",
            finding_ids=multi.events[0].finding_ids,
            assessment=Assessment(
                grade=None,
                candidate_grades=[CDGrade.IIIA, CDGrade.IIIB],
                why="Anestezie nejasná.",
                missing_information=["anestezie"],
            ),
        )
        previous = QualityAssessment(
            assessment_id="CASE-M3-qa-v1-preliminary",
            case_id="CASE-M3",
            version=1,
            status="preliminary",
            traffic_light="Yellow",
            explanation_cs="Otevřená událost.",
            grade=None,
            candidate_set=(CDGrade.I, CDGrade.IIIA, CDGrade.IIIB),
            cci=None,
            findings=multi.findings,
            events=[unresolved_e1, multi.events[1]],
            missing_information=["anestezie"],
            why="E1 a E2",
        )
        signoff = ClinicianSignOff(
            action="select",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.IIIB,
            comment_cs="Vybráno IIIb.",
            event_reviews=[
                EventReviewInput(event_id="E1", decision=EventReviewDecision.CONFIRMED),
                EventReviewInput(
                    event_id="E2",
                    decision=EventReviewDecision.NEEDS_INFORMATION,
                    comment="Chybí detaily E2.",
                ),
            ],
        )
        revised = revise_assessment(previous, signoff)
        indexed = self.rag.index_signoff(previous, revised, signoff)
        self.assertEqual(indexed, 2)
        by_id = {item["precedent_id"]: item for item in self.rag.list_feedback()}
        # E1 had unresolved ai_grade="" and no override -> must not falsely report agreed=True
        self.assertEqual(by_id["CASE-M3:E1"]["ai_grade"], "")
        self.assertEqual(by_id["CASE-M3:E1"]["clinician_grade"], "")
        self.assertFalse(by_id["CASE-M3:E1"]["agreed"])
        # E2 needs_information must not inherit E1's case-level IIIb grade
        self.assertEqual(by_id["CASE-M3:E2"]["clinician_grade"], "")
        self.assertFalse(by_id["CASE-M3:E2"]["agreed"])

    def test_retrieve_for_event_excludes_zero_event_case_records(self) -> None:
        span = [EvidenceSpan(doc_id="D1", text="Kontext", char_start=0, char_end=7)]
        zero_case = QualityAssessment(
            assessment_id="CASE-ZERO-CTX-qa-v1-preliminary",
            case_id="CASE-ZERO-CTX",
            version=1,
            status="preliminary",
            traffic_light="Red",
            explanation_cs="Bez komplikace.",
            grade=CDGrade.NONE,
            candidate_set=(CDGrade.NONE,),
            cci=0.0,
            findings=[
                Finding(
                    finding_id="F1",
                    kind=FindingKind.CONTEXT,
                    content="Pooperační kolekce zmíněna v anamnéze",
                    why="Kontext, nikoli nová komplikace.",
                    day_offset=4,
                    evidence=span,
                )
            ],
            events=[],
            why="Bez komplikace.",
        )
        signoff = ClinicianSignOff(
            action="select",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.NONE,
            comment_cs="Bez komplikací.",
        )
        self.rag.index_signoff(zero_case, revise_assessment(zero_case, signoff), signoff)
        self.assertEqual(self.rag.count(), 1)

        # Even though the CASE record matches keywords, Stage 2 per-event retrieval must exclude it
        precedents = self.rag.retrieve_for_event(findings(), ["F1", "F2"], min_similarity=0.0)
        self.assertEqual(precedents, [])

    def test_split_manifest_env_var_missing_raises_and_default_missing_warns(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            manifest_path = Path(tmpdir) / "custom_manifest.json"
            manifest_path.write_text(
                json.dumps({"cases": {"SYN-999": {"split": "BLIND"}}}),
                encoding="utf-8",
            )
            with patch.dict("os.environ", {"JIPITI_SPLIT_MANIFEST": str(manifest_path)}, clear=False):
                tags = load_split_tags()
                self.assertEqual(tags.get("SYN-999"), "BLIND")

            missing = Path(tmpdir) / "does_not_exist.json"
            with (
                patch.dict("os.environ", {"JIPITI_SPLIT_MANIFEST": str(missing)}, clear=False),
                self.assertRaises(FileNotFoundError),
            ):
                load_split_tags()

            with (
                patch.dict("os.environ", {"JIPITI_SPLIT_MANIFEST": ""}, clear=False),
                patch("jipiti.feedback_rag.DEFAULT_SPLIT_MANIFEST", missing),
                patch("jipiti.feedback_rag.Path.cwd", return_value=Path(tmpdir)),
                self.assertLogs("jipiti.feedback_rag", level="WARNING") as logs,
            ):
                self.assertEqual(load_split_tags(), {})
                self.assertTrue(any("BLIND" in msg for msg in logs.output))

    def test_split_manifest_lookup_and_blind_exclusion(self) -> None:
        manifest = {
            "cases": {
                "SYN-DEV": {"split": "DEV"},
                "SYN-BLIND": {"split": "BLIND"},
            }
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            manifest_path = Path(tmpdir) / "split_manifest.json"
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            rag = FeedbackRagService(
                embedder=self.embedder,
                store=InMemoryFeedbackRagStore(dim=8),
                exclude_blind=True,
                split_manifest_path=manifest_path,
            )

            for cid in ("SYN-DEV", "SYN-BLIND", "SYN-PROD"):
                prev = draft().model_copy(
                    update={"case_id": cid, "assessment_id": f"{cid}-qa-v1-preliminary"}
                )
                signoff = ClinicianSignOff(
                    action="correct",
                    practitioner="Practitioner/surgeon",
                    grade=CDGrade.IIIA,
                    comment_cs=f"Komentář {cid}",
                )
                rev = revise_assessment(prev, signoff)
                rag.index_signoff(prev, rev, signoff)

            by_case = {item["case_id"]: item for item in rag.list_feedback()}
            self.assertEqual(by_case["SYN-DEV"]["split_tag"], "DEV")
            self.assertEqual(by_case["SYN-BLIND"]["split_tag"], "BLIND")
            self.assertEqual(by_case["SYN-PROD"]["split_tag"], "PROD")

            # Querying as SYN-DEV excludes SYN-DEV (self) and SYN-BLIND (blind split)
            precedents = rag.retrieve_for_event(
                findings(),
                ["F1", "F2"],
                exclude_case_id="SYN-DEV",
                k=5,
                min_similarity=0.55,
            )
            self.assertEqual([p.case_id for p in precedents], ["SYN-PROD"])

            # High similarity threshold filters out non-matching cases
            empty = rag.retrieve_for_event(
                [
                    Finding(
                        finding_id="FX",
                        kind=FindingKind.DEVIATION,
                        content="Izolovaná infekce rány",
                        why="Infekce",
                        day_offset=6,
                        evidence=[EvidenceSpan(doc_id="D1", text="infekce", char_start=0, char_end=7)],
                    )
                ],
                ["FX"],
                min_similarity=0.55,
            )
            self.assertEqual(empty, [])


@unittest.skipUnless(HAS_AGENT, "pydantic-ai is not installed")
class Stage2PromptInjectionTests(unittest.TestCase):
    def _build_model(self, rag_retriever: Any) -> tuple[PydanticAIDecisionModel, list[str]]:
        model = PydanticAIDecisionModel(
            model_name="test-model",
            base_url="https://example.com/v1",
            api_key="test-key",
            rag_retriever=rag_retriever,
        )
        extracted_findings = findings(quote="Revize v CA.", doc_id="D1")
        captured_payloads: list[str] = []

        class _FakeExtract:
            def run_sync(self, *_args: Any, **_kwargs: Any) -> Any:
                return SimpleNamespace(output=FindingsOnly(findings=extracted_findings))

        class _FakeClassify:
            def run_sync(self, payload: str, **_kwargs: Any) -> Any:
                captured_payloads.append(payload)
                return SimpleNamespace(
                    output=Assessment(
                        grade=CDGrade.IIIA,
                        why="Zhodnoceno s přihlédnutím k precedentu.",
                    )
                )

        model._extract_agent = _FakeExtract()
        model._classify_agent = _FakeClassify()
        return model, captured_payloads

    def test_classify_instructions_document_rag_field(self) -> None:
        self.assertIn("similar_clinician_verified_cases", CLASSIFY_INSTRUCTIONS)

    def test_stage2_sends_enriched_payload_when_precedents_found(self) -> None:
        precedent = RagPrecedent(
            precedent_id="CASE-OLD:E1",
            case_id="CASE-OLD",
            event_id="E1",
            similarity=0.91,
            decision="dismissed",
            ai_grade="IIIb",
            clinician_grade="0",
            comment="Bylo v lokální anestezii, nikoli komplikace.",
            event_summary="[deviation D+4] Kolekce — odchylka",
        )

        class _StubRetriever:
            def __init__(self) -> None:
                self.excluded: list[str | None] = []

            def retrieve_for_event(
                self,
                _findings: Any,
                _finding_ids: Any,
                *,
                exclude_case_id: str | None = None,
                k: int = 3,
                min_similarity: float = 0.55,
            ) -> list[RagPrecedent]:
                self.excluded.append(exclude_case_id)
                return [precedent]

        retriever = _StubRetriever()
        model, payloads = self._build_model(retriever)
        result = model.analyze([Document("D1", "INP.Epikriza", 4, "Revize v CA.")], case_id="CASE-NEW")

        self.assertEqual(retriever.excluded, ["CASE-NEW"])
        self.assertEqual(len(payloads), 1)
        parsed = json.loads(payloads[0])
        self.assertIn("current_event_findings", parsed)
        self.assertIn("similar_clinician_verified_cases", parsed)
        self.assertEqual(parsed["similar_clinician_verified_cases"][0]["case_id"], "CASE-OLD")
        self.assertEqual(parsed["similar_clinician_verified_cases"][0]["clinician_decision"], "dismissed")
        self.assertEqual(parsed["similar_clinician_verified_cases"][0]["clinician_grade"], "0")
        self.assertEqual(len(result.rag_precedents), 1)
        self.assertEqual(result.rag_precedents[0].precedent_id, "CASE-OLD:E1")
        # Context findings attached to the event or floating stay in current_event_findings.
        self.assertEqual(
            [item["finding_id"] for item in parsed["current_event_findings"]], ["F1", "F2", "F3"]
        )

    def test_stage2_rag_and_decision_head_cooperate_cleanly(self) -> None:
        precedent = RagPrecedent(
            precedent_id="CASE-OLD:E1",
            case_id="CASE-OLD",
            event_id="E1",
            similarity=0.88,
            decision="confirmed",
            ai_grade="IIIa",
            clinician_grade="IIIb",
            comment="Výkon v CA.",
            event_summary="[deviation D+4] Kolekce",
        )
        head_payloads: list[str] = []

        class _StubRetriever:
            def retrieve_for_event(self, *_args: Any, **_kwargs: Any) -> list[RagPrecedent]:
                return [precedent]

        class _StubHead:
            model_id = "laya-test"

            def grade(self, payload: str) -> Assessment:
                head_payloads.append(payload)
                return Assessment(grade=CDGrade.IIIB, candidate_grades=[CDGrade.IIIB], why="head why")

        model, payloads = self._build_model(_StubRetriever())
        model.decision_head = _StubHead()
        result = model.analyze([Document("D1", "INP.Epikriza", 4, "Revize v CA.")], case_id="CASE-NEW")

        # LLM classifier gets the RAG-enriched object; decision head gets the plain findings+context list.
        self.assertIsInstance(json.loads(payloads[0]), dict)
        self.assertEqual(len(head_payloads), 1)
        parsed_head = json.loads(head_payloads[0])
        self.assertIsInstance(parsed_head, list)
        self.assertEqual([item["finding_id"] for item in parsed_head], ["F1", "F2", "F3"])
        self.assertEqual(result.events[0].assessment.grade, CDGrade.IIIA)
        self.assertEqual(result.events[0].assessment.candidate_grades, [CDGrade.IIIA, CDGrade.IIIB])
        self.assertEqual([p.precedent_id for p in result.rag_precedents], ["CASE-OLD:E1"])

    def test_stage2_keeps_plain_list_when_no_precedents_or_retriever_errors(self) -> None:
        class _FailingRetriever:
            def retrieve_for_event(self, *_args: Any, **_kwargs: Any) -> list[RagPrecedent]:
                raise RuntimeError("IRIS temporarily unavailable")

        model, payloads = self._build_model(_FailingRetriever())
        result = model.analyze([Document("D1", "INP.Epikriza", 4, "Revize v CA.")], case_id="CASE-NEW")

        self.assertEqual(len(payloads), 1)
        parsed = json.loads(payloads[0])
        self.assertIsInstance(parsed, list)
        self.assertEqual(result.rag_precedents, [])

    def test_stage2_deduplicates_precedents_across_multiple_events(self) -> None:
        multi = multi_event_analysis()
        model = PydanticAIDecisionModel(
            model_name="test-model",
            base_url="https://example.com/v1",
            api_key="test-key",
            rag_retriever=None,
        )

        class _MultiEventRetriever:
            def __init__(self) -> None:
                self.call_idx = 0

            def retrieve_for_event(
                self,
                findings: Any,
                finding_ids: Any,
                *,
                exclude_case_id: str | None = None,
                k: int = 3,
                min_similarity: float = 0.55,
            ) -> list[RagPrecedent]:
                del findings, finding_ids, exclude_case_id, k, min_similarity
                self.call_idx += 1
                if self.call_idx == 1:
                    return [
                        RagPrecedent(
                            precedent_id="CASE-A:E1",
                            case_id="CASE-A",
                            event_id="E1",
                            similarity=0.72,
                            decision="confirmed",
                            clinician_grade="IIIa",
                        ),
                        RagPrecedent(
                            precedent_id="CASE-B:E1",
                            case_id="CASE-B",
                            event_id="E1",
                            similarity=0.80,
                            decision="confirmed",
                            clinician_grade="II",
                        ),
                    ]
                return [
                    RagPrecedent(
                        precedent_id="CASE-A:E1",
                        case_id="CASE-A",
                        event_id="E1",
                        similarity=0.94,
                        decision="confirmed",
                        clinician_grade="IIIa",
                    )
                ]

        model._rag_retriever = _MultiEventRetriever()
        model._extract_agent = SimpleNamespace(
            run_sync=lambda *_a, **_kw: SimpleNamespace(output=FindingsOnly(findings=multi.findings))
        )
        model._classify_agent = SimpleNamespace(
            run_sync=lambda *_a, **_kw: SimpleNamespace(
                output=Assessment(grade=CDGrade.IIIA, why="Klasifikováno.")
            )
        )

        result = model.analyze([Document("CASE-DOC-001", "INP.Epikriza", 4, "Revize v CA.")], case_id="NEW")
        self.assertEqual([p.precedent_id for p in result.rag_precedents], ["CASE-A:E1", "CASE-B:E1"])
        self.assertAlmostEqual(result.rag_precedents[0].similarity, 0.94, places=5)

    def test_stage2_grade_zero_on_extracted_event_normalizes_to_yellow_open_event(self) -> None:
        model = PydanticAIDecisionModel(
            model_name="test-model",
            base_url="https://example.com/v1",
            api_key="test-key",
            rag_retriever=None,
        )
        extracted = findings(quote="Revize v CA.", doc_id="CASE-DOC-001")
        model._extract_agent = SimpleNamespace(
            run_sync=lambda *_a, **_kw: SimpleNamespace(output=FindingsOnly(findings=extracted))
        )
        model._classify_agent = SimpleNamespace(
            run_sync=lambda *_a, **_kw: SimpleNamespace(
                output=Assessment(
                    grade=CDGrade.NONE,
                    candidate_grades=[CDGrade.NONE],
                    why="Podobný případ byl zamítnut jako rutinní péče.",
                )
            )
        )

        # Must not crash QualityAssessment.consistent() -> HTTP 502; produces open Yellow draft
        assessment = AssessmentService(decision_model=model).assess(case("Revize v CA.", episode_id="C-G0"))
        self.assertEqual(assessment.traffic_light, "Yellow")
        self.assertIsNone(assessment.grade)
        self.assertIn(CDGrade.NONE, assessment.candidate_set)
        self.assertTrue(assessment.missing_information)


class ExplanationLengthBoundaryTests(unittest.TestCase):
    def test_long_why_with_rag_summary_and_warnings_stays_within_8000_chars(self) -> None:
        long_why = "Podrobné klinické zdůvodnění. " * 265  # ~7950 chars
        doc = Document("CASE-DOC-001", "INP.Epikriza", 4, "Revize bez uvedení anestezie.")
        parsed = SimpleNamespace(episode_id="CASE-LONG-EXPLANATION", documents=[doc])
        extracted = findings(quote="Revize bez uvedení anestezie.", doc_id="CASE-DOC-001")
        # Make one span ungrounded to trigger ungrounded warning as well
        extracted[0].evidence[0].char_start = None
        extracted[0].evidence[0].char_end = None
        events = assemble_events(extracted)
        long_precedents = [
            RagPrecedent(
                precedent_id=f"{'CASE-' + 'X' * 55}{i}:E1",
                case_id=f"{'CASE-' + 'X' * 55}{i}",
                event_id="E1",
                similarity=0.92,
                decision="confirmed",
                clinician_grade="IIIb",
            )
            for i in range(3)
        ]

        class _VerboseModel:
            descriptor = ModelProvenance(
                model_id="verbose",
                structured_output="native",
                prompt_fingerprint="test-prompt-verbose",
                endpoint="https://fhir.test",
                provider="fake",
            )

            def analyze(self, documents: Any, *, case_id: str | None = None) -> CaseAnalysis:
                del documents, case_id
                return CaseAnalysis(
                    findings=extracted,
                    events=[
                        EventAssessment(
                            event_id=events[0].event_id,
                            finding_ids=events[0].finding_ids,
                            assessment=Assessment(
                                grade=None,
                                candidate_grades=[CDGrade.IIIA, CDGrade.IIIB],
                                why=long_why[:7900],
                                missing_information=[
                                    "Chybí údaj o typu anestezie v operačním a anesteziologickém protokolu."
                                ],
                            ),
                        )
                    ],
                    rag_precedents=long_precedents,
                )

        result = AssessmentService(decision_model=_VerboseModel()).assess(parsed)
        self.assertLessEqual(len(result.explanation_cs), 8000)
        self.assertIn("RAG kontext (IRIS):", result.explanation_cs)
        self.assertIn("neukotvená", result.explanation_cs)


class EndToEndApiFeedbackLoopTests(unittest.TestCase):
    def test_signoff_indexes_and_second_assess_retrieves_precedents(self) -> None:
        repo = InMemoryFhirRepository()
        rag_service = FeedbackRagService(
            embedder=_KeywordEmbedder(),
            store=InMemoryFeedbackRagStore(dim=8),
        )
        decision_model = _RagAwareFakeModel(rag_service)

        def fake_parser(_xml: bytes, *, case_id: str | None = None) -> Any:
            return case("Revize kolekce v celkové anestezii.", episode_id=case_id or "CASE-001")

        client = TestClient(
            create_app(
                repository=repo,
                parser=fake_parser,
                decision_model=decision_model,
                feedback_rag_service=rag_service,
            )
        )

        # Health reports enabled with 0 entries initially
        health0 = client.get("/health").json()
        self.assertEqual(health0["feedback_rag"], {"enabled": True, "indexed_entries": 0})

        # 1. Assess Case 1 (no precedents yet)
        r1 = client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments />",
            headers={"Content-Type": "application/xml", "X-Case-ID": "CASE-001"},
        )
        self.assertEqual(r1.status_code, 200, r1.text)
        self.assertEqual(r1.json()["rag_precedents"], [])

        # 2. Clinician signs off Case 1 with override (disagreement)
        signoff_resp = client.post(
            "/api/v1/cases/CASE-001/sign-off",
            json={
                "action": "correct",
                "practitioner": "Practitioner/surgeon",
                "grade": "IIIa",
                "comment_cs": "Drenáž kolekce v lokální anestezii.",
                "event_reviews": [
                    {
                        "event_id": "E1",
                        "decision": "confirmed",
                        "grade": "IIIa",
                        "comment": "Potvrzeno jako IIIa (LA).",
                    }
                ],
            },
        )
        self.assertEqual(signoff_resp.status_code, 200, signoff_resp.text)

        # Verify health and /api/v1/rag/feedback
        health1 = client.get("/health").json()
        self.assertEqual(health1["feedback_rag"], {"enabled": True, "indexed_entries": 1})

        fb_resp = client.get("/api/v1/rag/feedback")
        self.assertEqual(fb_resp.status_code, 200, fb_resp.text)
        fb_body = fb_resp.json()
        self.assertEqual(fb_body["count"], 1)
        self.assertEqual(fb_body["items"][0]["case_id"], "CASE-001")
        self.assertEqual(fb_body["items"][0]["clinician_grade"], "IIIa")
        self.assertFalse(fb_body["items"][0]["agreed"])

        # 3. Assess Case 2 -> automatically retrieves Case 1 precedent
        r2 = client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments />",
            headers={"Content-Type": "application/xml", "X-Case-ID": "CASE-002"},
        )
        self.assertEqual(r2.status_code, 200, r2.text)
        body2 = r2.json()
        self.assertEqual(len(body2["rag_precedents"]), 1)
        self.assertEqual(body2["rag_precedents"][0]["case_id"], "CASE-001")
        self.assertEqual(body2["rag_precedents"][0]["clinician_grade"], "IIIa")
        self.assertIn("RAG kontext (IRIS):", body2["explanation_cs"])
        self.assertIn("CASE-001: IIIa", body2["explanation_cs"])

    def test_rag_endpoint_returns_503_and_health_disabled_when_unconfigured(self) -> None:
        with patch.dict("os.environ", {"JIPITI_VECTOR_ENABLED": "0", "JIPITI_RAG_ENABLED": "0"}):
            client = TestClient(
                create_app(
                    repository=InMemoryFhirRepository(),
                    decision_model=_RagAwareFakeModel(
                        FeedbackRagService(_KeywordEmbedder(), InMemoryFeedbackRagStore(dim=8))
                    ),
                )
            )
        self.assertEqual(client.get("/api/v1/rag/feedback").status_code, 503)
        self.assertEqual(client.get("/health").json()["feedback_rag"], {"enabled": False})

    def test_signoff_never_fails_when_feedback_indexing_raises(self) -> None:
        repo = InMemoryFhirRepository()
        repo.save_revision(draft())

        class _BrokenRag:
            def index_signoff(self, *_args: Any, **_kwargs: Any) -> int:
                raise RuntimeError("IRIS SQL offline")

            def count(self) -> int:
                return 0

            def list_feedback(self, limit: int = 100) -> list[dict[str, Any]]:
                return []

        client = TestClient(
            create_app(
                repository=repo,
                decision_model=_RagAwareFakeModel(
                    FeedbackRagService(_KeywordEmbedder(), InMemoryFeedbackRagStore(dim=8))
                ),
                feedback_rag_service=cast(FeedbackRagService, _BrokenRag()),
            )
        )
        response = client.post(
            "/api/v1/cases/CASE-001/sign-off",
            json={
                "action": "select",
                "practitioner": "Practitioner/surgeon",
                "grade": "IIIb",
                "comment_cs": "OK",
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(repo.get_assessment("CASE-001").status, "final")

    def test_default_feedback_rag_service_reuses_vector_embedder_and_respects_env(self) -> None:
        from jipiti.feedback_store import IrisFeedbackRagStore
        from jipiti.vector_store import IrisVectorConfig

        shared_embedder = _KeywordEmbedder()
        shared_config = IrisVectorConfig(host="iris-shared", port=1972)
        fake_vec_service = SimpleNamespace(
            embedder=shared_embedder,
            store=SimpleNamespace(config=shared_config),
        )

        with patch.dict("os.environ", {"JIPITI_VECTOR_ENABLED": "1", "JIPITI_RAG_ENABLED": "0"}, clear=True):
            self.assertIsNone(_default_feedback_rag_service(cast(Any, fake_vec_service)))

        with (
            patch.dict("os.environ", {"JIPITI_VECTOR_ENABLED": "1"}, clear=True),
            patch("jipiti.feedback_store.IrisFeedbackRagStore.ensure_schema") as mock_schema,
        ):
            rag = _default_feedback_rag_service(cast(Any, fake_vec_service))
            assert rag is not None
            self.assertIs(rag.embedder, shared_embedder)
            assert isinstance(rag.store, IrisFeedbackRagStore)
            self.assertIs(rag.store.config, shared_config)
            self.assertTrue(rag.exclude_blind)
            mock_schema.assert_called_once()

        # Startup must fail open when IRIS SQL is unavailable during ensure_schema()
        with (
            patch.dict("os.environ", {"JIPITI_VECTOR_ENABLED": "1"}, clear=True),
            patch(
                "jipiti.feedback_store.IrisFeedbackRagStore.ensure_schema",
                side_effect=ConnectionError("IRIS SQL down at boot"),
            ),
            self.assertLogs("jipiti.api", level="WARNING") as logs,
        ):
            rag_deferred = _default_feedback_rag_service(cast(Any, fake_vec_service))
            assert rag_deferred is not None
            assert isinstance(rag_deferred.store, IrisFeedbackRagStore)
            self.assertFalse(rag_deferred.store._schema_ensured)
            self.assertTrue(any("Deferred feedback RAG schema" in msg for msg in logs.output))

    def test_live_amend_uses_original_ai_draft_and_matches_backfill(self) -> None:
        import scripts.backfill_vectors as backfill

        repo = InMemoryFhirRepository()
        rag_service = FeedbackRagService(
            embedder=_KeywordEmbedder(),
            store=InMemoryFeedbackRagStore(dim=8),
        )
        decision_model = _RagAwareFakeModel(rag_service, grade=CDGrade.IIIB)

        def fake_parser(_xml: bytes, *, case_id: str | None = None) -> Any:
            return case("Revize kolekce v celkové anestezii.", episode_id=case_id or "CASE-AMEND")

        client = TestClient(
            create_app(
                repository=repo,
                parser=fake_parser,
                decision_model=decision_model,
                feedback_rag_service=rag_service,
            )
        )

        # v1 preliminary draft (AI grade IIIb)
        r1 = client.post(
            "/api/v1/cases/assess",
            content=b"<PatientDocuments />",
            headers={"Content-Type": "application/xml", "X-Case-ID": "CASE-AMEND"},
        )
        self.assertEqual(r1.status_code, 200, r1.text)

        # v2 final with DISMISSED review on E1 (stale review that v3 amend will supersede)
        r2 = client.post(
            "/api/v1/cases/CASE-AMEND/sign-off",
            json={
                "action": "correct",
                "practitioner": "Practitioner/surgeon",
                "grade": "IIIa",
                "comment_cs": "Prvotně opraveno na IIIa.",
                "event_reviews": [
                    {
                        "event_id": "E1",
                        "decision": "dismissed",
                        "comment": "Prvotně zamítnuto.",
                    }
                ],
            },
        )
        self.assertEqual(r2.status_code, 200, r2.text)

        # v3 amend to IIIb -> must recover v1 AI grade (IIIb) and override stale v2 dismissed review
        r3 = client.post(
            "/api/v1/cases/CASE-AMEND/sign-off",
            json={
                "action": "amend",
                "practitioner": "Practitioner/chief",
                "grade": "IIIb",
                "comment_cs": "Po revizi dokumentace potvrzen výkon v CA (IIIb).",
            },
        )
        self.assertEqual(r3.status_code, 200, r3.text)

        live_item = rag_service.list_feedback()[0]
        self.assertEqual(live_item["ai_grade"], "IIIb")
        self.assertEqual(live_item["clinician_grade"], "IIIb")
        self.assertTrue(live_item["agreed"])
        self.assertEqual(live_item["decision"], "case_correct")
        self.assertIn("potvrzen výkon v CA", live_item["clinician_comment"])

        # Backfill from the same canonical FHIR repo must produce the identical verdict
        rebuilt_rag = FeedbackRagService(
            embedder=_KeywordEmbedder(),
            store=InMemoryFeedbackRagStore(dim=8),
        )
        backfill.backfill_feedback_from_repository(repo, rebuilt_rag)
        rebuilt_item = rebuilt_rag.list_feedback()[0]
        self.assertEqual(rebuilt_item["ai_grade"], live_item["ai_grade"])
        self.assertEqual(rebuilt_item["clinician_grade"], live_item["clinician_grade"])
        self.assertEqual(rebuilt_item["agreed"], live_item["agreed"])
        self.assertEqual(rebuilt_item["decision"], live_item["decision"])


class BackfillFeedbackTests(unittest.TestCase):
    def test_backfill_rebuilds_feedback_cache_from_canonical_fhir(self) -> None:
        import scripts.backfill_vectors as backfill

        repo = InMemoryFhirRepository()
        case1 = case("Revize v celkové anestezii.", episode_id="CASE-FINAL")
        draft1 = AssessmentService(
            decision_model=_RagAwareFakeModel(
                FeedbackRagService(_KeywordEmbedder(), InMemoryFeedbackRagStore(dim=8))
            )
        ).assess(case1)
        repo.create_assessment(case1, draft1)

        signoff1 = ClinicianSignOff(
            action="correct",
            practitioner="Practitioner/surgeon",
            grade=CDGrade.IIIA,
            comment_cs="Opraveno na IIIa.",
            event_reviews=[
                EventReviewInput(
                    event_id="E1",
                    decision=EventReviewDecision.CONFIRMED,
                    grade=CDGrade.IIIA,
                    comment="Drenáž v LA.",
                )
            ],
        )
        final1 = revise_assessment(draft1, signoff1)
        repo.save_revision(final1)

        # Second case stays preliminary and must be skipped
        case2 = case("Revize v celkové anestezii.", episode_id="CASE-PRELIM")
        draft2 = AssessmentService(
            decision_model=_RagAwareFakeModel(
                FeedbackRagService(_KeywordEmbedder(), InMemoryFeedbackRagStore(dim=8))
            )
        ).assess(case2)
        repo.create_assessment(case2, draft2)

        rebuilt_store = InMemoryFeedbackRagStore(dim=8)
        rebuilt_rag = FeedbackRagService(embedder=_KeywordEmbedder(), store=rebuilt_store)

        result = backfill.backfill_feedback_from_repository(repo, rebuilt_rag)
        self.assertEqual(result["cases_processed"], 1)
        self.assertEqual(result["cases_skipped"], 1)
        self.assertEqual(result["indexed_entries"], 1)
        self.assertEqual(result["errors"], [])

        items = rebuilt_rag.list_feedback()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["case_id"], "CASE-FINAL")
        self.assertEqual(items[0]["ai_grade"], "IIIb")
        self.assertEqual(items[0]["clinician_grade"], "IIIa")
        self.assertFalse(items[0]["agreed"])


if __name__ == "__main__":
    unittest.main()
