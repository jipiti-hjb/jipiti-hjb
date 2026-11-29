"""CLI backfill vector indexing pipeline from canonical FHIR DocumentReference resources.

Idempotently extracts clinical documents from IRIS FHIR, embeds patient passages using
LocalE5Embedder, and upserts embeddings into IrisVectorStore.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict
from types import SimpleNamespace
from typing import Any

import httpx

from jipiti.fhir import CASE_SYSTEM
from jipiti.store import assessment_from_bundle
from jipiti.vector_index import FhirDocumentSource, IndexSummary, VectorIndexer


def get_vector_store_components() -> tuple[type, type]:
    """Lazily import IrisVectorConfig and IrisVectorStore, providing clear error if absent."""
    try:
        from jipiti.vector_store import IrisVectorConfig, IrisVectorStore  # type: ignore[import-not-found]

        return IrisVectorConfig, IrisVectorStore
    except ImportError as exc:
        raise RuntimeError(
            f"IrisVectorStore is unavailable. Failed to import from jipiti.vector_store: {exc}"
        ) from exc


def get_feedback_store_class() -> type:
    """Lazily import IrisFeedbackRagStore."""
    from jipiti.feedback_store import IrisFeedbackRagStore

    return IrisFeedbackRagStore


def _reconstruct_original_draft(
    history_bundle: dict[str, Any],
    original_draft_id: str | None,
) -> Any | None:
    """Reconstruct the linked preliminary AI draft Composition from a FHIR history bundle."""
    entries = history_bundle.get("entry", [])
    compositions = [
        entry["resource"]
        for entry in entries
        if isinstance(entry.get("resource"), dict)
        and entry["resource"].get("resourceType") == "Composition"
        and (entry["resource"].get("identifier") or {}).get("system") == CASE_SYSTEM
    ]
    target_comp: dict[str, Any] | None = None
    if original_draft_id:
        target_comp = next((c for c in compositions if c.get("id") == original_draft_id), None)
    if target_comp is None:
        prelims = [c for c in compositions if c.get("status") == "preliminary"]
        if prelims:
            target_comp = prelims[-1]
    if target_comp is None:
        return None

    filtered_entries = [
        entry
        for entry in entries
        if isinstance(entry.get("resource"), dict)
        and (
            entry["resource"].get("resourceType") != "Composition"
            or entry["resource"].get("id") == target_comp.get("id")
        )
    ]
    return assessment_from_bundle(
        {
            "resourceType": "Bundle",
            "type": "searchset",
            "entry": filtered_entries,
        }
    )


def backfill_feedback_from_repository(
    repository: Any,
    feedback_rag_service: Any,
    *,
    case_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Rebuild Jipiti.FeedbackRagCache from canonical final/amended FHIR Compositions."""
    target_ids = (
        list(case_ids)
        if case_ids is not None
        else [assessment.case_id for assessment in repository.list_assessments()]
    )
    indexed_entries = 0
    cases_processed = 0
    cases_skipped = 0
    errors: list[str] = []

    for case_id in target_ids:
        try:
            history_bundle = repository.history(case_id)
            latest = assessment_from_bundle(history_bundle)
            if latest.status not in ("final", "amended"):
                cases_skipped += 1
                continue
            previous = _reconstruct_original_draft(history_bundle, latest.original_ai_draft_id) or latest
            action = "select" if previous.grade == latest.grade else "correct"
            signoff = SimpleNamespace(action=action, comment_cs=latest.explanation_cs)
            indexed_entries += int(feedback_rag_service.index_signoff(previous, latest, signoff))
            cases_processed += 1
        except Exception as exc:
            errors.append(f"{case_id}: {exc}")

    return {
        "indexed_entries": indexed_entries,
        "cases_processed": cases_processed,
        "cases_skipped": cases_skipped,
        "errors": errors,
    }


def get_embedder(model_name: str, cache_dir: str | None = None) -> Any:
    """Lazily import and instantiate LocalE5Embedder."""
    from jipiti.similarity import LocalE5Embedder

    return LocalE5Embedder(model_name=model_name, cache_dir=cache_dir)


def run_backfill(
    *,
    fhir_url: str = "",
    fhir_user: str = "",
    fhir_password: str = "",
    iris_host: str = "localhost",
    iris_port: int = 1972,
    iris_namespace: str = "FHIRSERVER",
    iris_username: str = "",
    iris_password: str = "",
    model_name: str = "intfloat/multilingual-e5-small",
    model_cache: str | None = None,
    page_size: int = 500,
    max_pages: int = 20,
    max_chars: int = 6000,
    timeout: float = 60.0,
    case_ids: Sequence[str] | None = None,
    include_feedback: bool = False,
    store_factory: Callable[..., Any] | None = None,
    feedback_store_factory: Callable[..., Any] | None = None,
    feedback_repository: Any | None = None,
    config_factory: Callable[..., Any] | None = None,
    embedder_factory: Callable[..., Any] | None = None,
    grade_lookup: Callable[[str], Any] | None = None,
    client: httpx.Client | None = None,
) -> IndexSummary:
    """Execute vector backfill pipeline using configured or injected components."""
    fhir_url = fhir_url or os.getenv("JIPITI_FHIR_URL", "http://localhost:52773/fhir/r4").rstrip("/")
    fhir_user = fhir_user or os.getenv("JIPITI_FHIR_USER", os.getenv("FHIR_USER", ""))
    fhir_password = fhir_password or os.getenv("JIPITI_FHIR_PASSWORD", os.getenv("FHIR_PASSWORD", ""))

    iris_host = iris_host or os.getenv("IRIS_HOST", "localhost")
    iris_port = int(iris_port or os.getenv("IRIS_PORT", "1972"))
    iris_namespace = iris_namespace or os.getenv("IRIS_NAMESPACE", "FHIRSERVER")
    iris_username = iris_username or os.getenv("IRIS_USERNAME") or fhir_user or "SuperUser"
    iris_password = iris_password or os.getenv("IRIS_PASSWORD") or fhir_password
    model_name = model_name or os.getenv("JIPITI_VECTOR_MODEL", "intfloat/multilingual-e5-small")
    model_cache = model_cache or os.getenv("JIPITI_MODEL_CACHE") or os.getenv("FASTEMBED_CACHE_PATH")

    # 1. Initialize VectorSink
    if store_factory is None or config_factory is None:
        cfg_cls, str_cls = get_vector_store_components()
        config_factory = config_factory or cfg_cls
        store_factory = store_factory or str_cls

    sink_config = config_factory(
        host=iris_host,
        port=iris_port,
        namespace=iris_namespace,
        username=iris_username,
        password=iris_password,
    )
    sink = store_factory(sink_config)
    if hasattr(sink, "ensure_schema") and callable(sink.ensure_schema):
        sink.ensure_schema()

    # 2. Initialize Embedder
    if embedder_factory is not None:
        embedder = embedder_factory()
    else:
        embedder = get_embedder(model_name, model_cache)

    # 3. Create HTTP client and source
    def _execute_with_client(http_client: httpx.Client) -> IndexSummary:
        nonlocal grade_lookup
        source = FhirDocumentSource(
            http_client,
            page_size=page_size,
            max_pages=max_pages,
            max_chars=max_chars,
        )

        if grade_lookup is None:
            from jipiti.store import IrisFhirRepository

            repo = IrisFhirRepository(http_client)

            def default_grade_lookup(case_id: str) -> tuple[str | None, float | None]:
                try:
                    assessment = repo.get_assessment(case_id)
                    grade_val = (
                        assessment.grade.value
                        if hasattr(assessment.grade, "value")
                        else str(assessment.grade)
                    )
                    return grade_val, assessment.cci
                except LookupError:
                    return None, None

            grade_lookup = default_grade_lookup

        indexer = VectorIndexer(
            source=source,
            embedder=embedder,
            sink=sink,
            grade_lookup=grade_lookup,
        )
        summary = indexer.index_all(case_ids=case_ids)

        if include_feedback:
            from jipiti.feedback_rag import FeedbackRagService
            from jipiti.store import IrisFhirRepository

            fb_store_cls = feedback_store_factory or get_feedback_store_class()
            fb_store = fb_store_cls(sink_config)
            if hasattr(fb_store, "ensure_schema") and callable(fb_store.ensure_schema):
                fb_store.ensure_schema()
            fb_service = FeedbackRagService(embedder=embedder, store=fb_store)
            repo_for_feedback = feedback_repository or IrisFhirRepository(http_client)
            fb_result = backfill_feedback_from_repository(
                repo_for_feedback,
                fb_service,
                case_ids=case_ids,
            )
            for err in fb_result["errors"]:
                summary.failed += 1
                summary.errors.append(f"feedback:{err}")

        return summary

    if client is not None:
        return _execute_with_client(client)

    with httpx.Client(
        base_url=fhir_url,
        auth=(fhir_user, fhir_password) if fhir_user else None,
        timeout=timeout,
    ) as owned_client:
        return _execute_with_client(owned_client)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill vector embeddings from canonical FHIR resources.")
    parser.add_argument("--fhir-url", default=os.getenv("JIPITI_FHIR_URL", "http://localhost:52773/fhir/r4"))
    parser.add_argument("--fhir-user", default=os.getenv("JIPITI_FHIR_USER", os.getenv("FHIR_USER", "")))
    parser.add_argument(
        "--fhir-password", default=os.getenv("JIPITI_FHIR_PASSWORD", os.getenv("FHIR_PASSWORD", ""))
    )
    parser.add_argument("--iris-host", default=os.getenv("IRIS_HOST", "localhost"))
    parser.add_argument("--iris-port", type=int, default=int(os.getenv("IRIS_PORT", "1972")))
    parser.add_argument("--iris-namespace", default=os.getenv("IRIS_NAMESPACE", "FHIRSERVER"))
    parser.add_argument("--iris-user", default=os.getenv("IRIS_USERNAME", ""))
    parser.add_argument("--iris-password", default=os.getenv("IRIS_PASSWORD", ""))
    parser.add_argument("--model", default=os.getenv("JIPITI_VECTOR_MODEL", "intfloat/multilingual-e5-small"))
    parser.add_argument("--model-cache", default=os.getenv("JIPITI_MODEL_CACHE", None))
    parser.add_argument("--page-size", type=int, default=500)
    parser.add_argument("--max-pages", type=int, default=20)
    parser.add_argument("--max-chars", type=int, default=6000)
    parser.add_argument("--timeout", type=float, default=60.0)
    parser.add_argument("--case-ids", nargs="*", default=None)
    parser.add_argument(
        "--include-feedback",
        action="store_true",
        default=False,
        help="Also rebuild Jipiti.FeedbackRagCache from final/amended FHIR Compositions.",
    )

    args = parser.parse_args(argv)

    try:
        summary = run_backfill(
            fhir_url=args.fhir_url,
            fhir_user=args.fhir_user,
            fhir_password=args.fhir_password,
            iris_host=args.iris_host,
            iris_port=args.iris_port,
            iris_namespace=args.iris_namespace,
            iris_username=args.iris_user,
            iris_password=args.iris_password,
            model_name=args.model,
            model_cache=args.model_cache,
            page_size=args.page_size,
            max_pages=args.max_pages,
            max_chars=args.max_chars,
            timeout=args.timeout,
            case_ids=args.case_ids,
            include_feedback=args.include_feedback,
        )
        print(json.dumps(asdict(summary), ensure_ascii=False, indent=2))
        return 1 if summary.failed else 0
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
