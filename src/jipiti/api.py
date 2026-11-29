"""HTTP API boundary for the future frontend. Demo practitioner references are not production authentication."""

from __future__ import annotations

import functools
import logging
import os
import xml.etree.ElementTree as ET
from collections.abc import Callable
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .decision import (
    DecisionModel,
    DecisionModelError,
    DecisionModelUnavailable,
    PydanticAIDecisionModel,
)
from .extraction import EvidenceError
from .feedback_rag import FeedbackRagService
from .models import CaseSummary, validate_fhir_id
from .service import AssessmentService, ClinicianSignOff, revise_assessment
from .store import (
    AssessmentCorrupt,
    AssessmentNotFound,
    AssessmentRepository,
    CaseContextNotFound,
    InMemoryFhirRepository,
    IrisFhirRepository,
    original_draft_from_bundle,
)
from .vector_service import CaseVectorService

LOGGER = logging.getLogger(__name__)
MAX_XML_BYTES = 10 * 1024 * 1024


def _iris_vector_config_from_env() -> Any:
    from .vector_store import IrisVectorConfig

    return IrisVectorConfig(
        host=os.getenv("IRIS_HOST", "localhost"),
        port=int(os.getenv("IRIS_PORT", "1972")),
        namespace=os.getenv("IRIS_NAMESPACE", "FHIRSERVER"),
        username=os.getenv("IRIS_USERNAME", os.getenv("JIPITI_FHIR_USER", "SuperUser")),
        password=os.getenv("IRIS_PASSWORD", os.getenv("JIPITI_FHIR_PASSWORD", "")),
    )


def _default_vector_service() -> CaseVectorService | None:
    if os.getenv("JIPITI_VECTOR_ENABLED", "").strip().lower() not in {"1", "true", "yes"}:
        return None
    from .similarity import LocalE5Embedder
    from .vector_store import IrisVectorStore

    config = _iris_vector_config_from_env()
    store = IrisVectorStore(config)
    store.ensure_schema()
    return CaseVectorService(
        embedder=LocalE5Embedder(cache_dir=os.getenv("FASTEMBED_CACHE_PATH")),
        store=store,
    )


def _default_feedback_rag_service(vector_service: CaseVectorService | None) -> FeedbackRagService | None:
    vector_enabled = os.getenv("JIPITI_VECTOR_ENABLED", "").strip().lower() in {"1", "true", "yes"}
    rag_setting = os.getenv("JIPITI_RAG_ENABLED")
    if rag_setting is None or not rag_setting.strip():
        rag_enabled = vector_enabled
    else:
        rag_enabled = rag_setting.strip().lower() in {"1", "true", "yes"}
    if not rag_enabled:
        return None

    from .feedback_store import IrisFeedbackRagStore
    from .similarity import LocalE5Embedder
    from .vector_store import IrisVectorConfig

    store_config = getattr(getattr(vector_service, "store", None), "config", None)
    config = store_config if isinstance(store_config, IrisVectorConfig) else _iris_vector_config_from_env()

    existing_embedder = getattr(vector_service, "embedder", None)
    if (
        existing_embedder is not None
        and hasattr(existing_embedder, "embed_passage")
        and hasattr(existing_embedder, "embed_query")
    ):
        embedder = existing_embedder
    else:
        embedder = LocalE5Embedder(cache_dir=os.getenv("FASTEMBED_CACHE_PATH"))

    store = IrisFeedbackRagStore(config)
    try:
        store.ensure_schema()
    except Exception as error:
        LOGGER.warning("Deferred feedback RAG schema initialization (IRIS unavailable at startup): %s", error)
    exclude_blind = os.getenv("JIPITI_RAG_EXCLUDE_BLIND", "1").strip().lower() not in {"0", "false", "no"}
    split_manifest = os.getenv("JIPITI_SPLIT_MANIFEST", "").strip() or None
    return FeedbackRagService(
        embedder=embedder,
        store=store,
        exclude_blind=exclude_blind,
        split_manifest_path=split_manifest,
    )


def _default_repository() -> tuple[AssessmentRepository, httpx.Client | None]:
    url = os.getenv("JIPITI_FHIR_URL", "").strip()
    if not url:
        return InMemoryFhirRepository(), None
    client = httpx.Client(
        base_url=url,
        auth=(os.environ["JIPITI_FHIR_USER"], os.environ["JIPITI_FHIR_PASSWORD"])
        if os.getenv("JIPITI_FHIR_USER")
        else None,
        timeout=float(os.getenv("JIPITI_FHIR_TIMEOUT_SECONDS", "60")),
    )
    return IrisFhirRepository(client), client


def create_app(
    *,
    repository: AssessmentRepository | None = None,
    parser: Callable[..., Any] | None = None,
    decision_model: DecisionModel | None = None,
    vector_service: CaseVectorService | None = None,
    feedback_rag_service: FeedbackRagService | None = None,
) -> FastAPI:
    demo_mode = os.getenv("JIPITI_DEMO_MODE", "").strip().lower() in {"1", "true", "yes"}
    client = None
    if repository is None:
        if demo_mode:
            repository = InMemoryFhirRepository()
        else:
            repository, client = _default_repository()
    if vector_service is None and not demo_mode:
        vector_service = _default_vector_service()
    if feedback_rag_service is None and not demo_mode:
        feedback_rag_service = _default_feedback_rag_service(vector_service)
    demo_model = False
    if decision_model is None:
        if demo_mode:
            from .demo import DemoDecisionModel

            decision_model = DemoDecisionModel()
            demo_model = True
        else:
            decision_model = PydanticAIDecisionModel.from_env(rag_retriever=feedback_rag_service)
    service = AssessmentService(decision_model=decision_model)
    if demo_model and isinstance(repository, InMemoryFhirRepository):
        from .demo import seed_demo

        seed_demo(repository, service)
    parse_fn = parser

    @asynccontextmanager
    async def lifespan(_app):
        yield
        if client is not None:
            client.close()

    application = FastAPI(
        title="Jipiti Surgical Quality Assessment",
        version="0.2.0",
        description="Backend core; all assessments persist as FHIR R4 with immutable clinician provenance. Demo practitioner identifiers are not authentication.",
        lifespan=lifespan,
    )
    application.state.repository = repository
    application.state.decision_model = decision_model
    application.state.vector_service = vector_service
    application.state.feedback_rag_service = feedback_rag_service
    origins = [
        origin.strip()
        for origin in os.getenv(
            "JIPITI_CORS_ORIGINS",
            "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3050,"
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,"
            "http://127.0.0.1:5174",
        ).split(",")
        if origin.strip()
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(AssessmentNotFound)
    async def missing(_request, error):
        return JSONResponse(status_code=404, content={"detail": "Quality Assessment not found."})

    @application.exception_handler(CaseContextNotFound)
    async def missing_context(_request, error):
        return JSONResponse(status_code=404, content={"detail": "Case context not found."})

    @application.exception_handler(AssessmentCorrupt)
    async def corrupt(_request, error):
        LOGGER.warning("Corrupt assessment: %s", type(error).__name__)
        return JSONResponse(status_code=500, content={"detail": "Stored assessment is corrupt."})

    @application.exception_handler(ValueError)
    async def invalid(_request, error):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @application.exception_handler(DecisionModelUnavailable)
    async def unavailable(_request, error):
        return JSONResponse(status_code=503, content={"detail": str(error)})

    @application.exception_handler(EvidenceError)
    async def ungrounded(_request, error):
        LOGGER.warning("Evidence validation failed: %s", type(error).__name__)
        return JSONResponse(status_code=502, content={"detail": "Assessment evidence validation failed."})

    @application.exception_handler(DecisionModelError)
    async def model_failed(_request, error):
        LOGGER.warning("Decision model failed: %s", type(error).__name__)
        return JSONResponse(status_code=502, content={"detail": "Decision model failed."})

    @application.get("/health")
    def health():
        vector_status: dict[str, Any] = {"enabled": vector_service is not None}
        if vector_service is not None:
            try:
                vector_status["indexed_cases"] = vector_service.count()
            except Exception as error:
                vector_status["error"] = str(error)
        feedback_rag_status: dict[str, Any] = {"enabled": feedback_rag_service is not None}
        if feedback_rag_service is not None:
            try:
                feedback_rag_status["indexed_entries"] = feedback_rag_service.count()
            except Exception as error:
                feedback_rag_status["error"] = str(error)
        descriptor = getattr(decision_model, "descriptor", None)
        return {
            "status": "ok",
            "repository": type(repository).__name__,
            "decision_model": descriptor.model_id
            if descriptor is not None
            else getattr(decision_model, "name", "not-configured"),
            "decision_model_prompt": descriptor.prompt_fingerprint if descriptor is not None else None,
            # A configured head fails closed on error, so its absence must be visible here.
            "decision_head": descriptor.decision_model_id
            if descriptor is not None and descriptor.decision_model_id
            else None,
            "structured_output": descriptor.structured_output if descriptor is not None else None,
            "decision_model_endpoint": descriptor.endpoint if descriptor is not None else None,
            "demo_mode": demo_mode,
            "calibration": "not-configured",
            "persistence": "FHIR R4 resources"
            if isinstance(repository, IrisFhirRepository)
            else "in-memory FHIR resources (non-production)",
            "vectors": vector_status,
            "feedback_rag": feedback_rag_status,
        }

    @application.post("/api/v1/cases/assess")
    async def assess(request: Request):
        nonlocal parse_fn
        declared_length = request.headers.get("content-length")
        if declared_length and declared_length.isdigit() and int(declared_length) > MAX_XML_BYTES:
            raise HTTPException(status_code=413, detail="XML body too large.")
        payload = bytearray()
        async for chunk in request.stream():
            if len(payload) + len(chunk) > MAX_XML_BYTES:
                raise HTTPException(status_code=413, detail="XML body too large.")
            payload.extend(chunk)
        payload = bytes(payload)
        if not payload.strip():
            raise ValueError("Prázdné XML tělo požadavku.")
        if parse_fn is None:
            from .ingestion import parse_case_xml

            parse_fn = parse_case_xml
        case_id = request.headers.get("X-Case-ID")
        if case_id:
            validate_fhir_id(case_id, field="X-Case-ID")
        parse_call = (
            functools.partial(parse_fn, payload, case_id=case_id)
            if case_id
            else functools.partial(parse_fn, payload)
        )
        try:
            case = await run_in_threadpool(parse_call)
        except ET.ParseError as error:
            raise ValueError("Neplatné XML tělo požadavku.") from error
        assessment = await run_in_threadpool(service.assess, case)
        await run_in_threadpool(repository.create_assessment, case, assessment)
        if vector_service is not None:
            try:
                await run_in_threadpool(vector_service.index_case, case, assessment)
            except Exception as error:
                LOGGER.warning("Derived vector indexing failed for %s: %s", case.episode_id, error)
        return assessment

    @application.get("/api/v1/cases")
    def list_cases():
        return {"items": [CaseSummary.from_assessment(item) for item in repository.list_assessments()]}

    @application.get("/api/v1/cases/{case_id}")
    def current_assessment(case_id: str):
        validate_fhir_id(case_id, field="case_id")
        return repository.get_assessment(case_id)

    @application.get("/api/v1/cases/{case_id}/context")
    def case_context(case_id: str):
        validate_fhir_id(case_id, field="case_id")
        return repository.get_case_context(case_id)

    @application.get("/api/v1/cases/{case_id}/history")
    def history(case_id: str):
        validate_fhir_id(case_id, field="case_id")
        return repository.history(case_id)

    @application.get("/api/v1/cases/{case_id}/similar")
    def similar(case_id: str, k: int = Query(default=5, ge=1, le=50)):
        validate_fhir_id(case_id, field="case_id")
        if vector_service is None:
            return JSONResponse(status_code=503, content={"detail": "IRIS vector cache is not configured."})
        return {"case_id": case_id, "k": k, "items": vector_service.similar(case_id, k)}

    @application.get("/api/v1/rag/feedback")
    def list_rag_feedback(limit: int = Query(default=50, ge=1, le=500)):
        if feedback_rag_service is None:
            return JSONResponse(status_code=503, content={"detail": "Feedback RAG cache is not configured."})
        return {
            "count": feedback_rag_service.count(),
            "items": feedback_rag_service.list_feedback(limit=limit),
        }

    @application.post("/api/v1/cases/{case_id}/sign-off")
    def signoff(case_id: str, decision: ClinicianSignOff):
        validate_fhir_id(case_id, field="case_id")
        previous = repository.get_assessment(case_id)
        revised = revise_assessment(previous, decision)
        repository.save_revision(revised)
        if (
            vector_service is not None
            and hasattr(vector_service, "update_metadata")
            and revised.grade is not None
            and revised.cci is not None
        ):
            try:
                vector_service.update_metadata(case_id, revised.grade.value, revised.cci)
            except Exception as error:
                LOGGER.warning("Derived vector metadata refresh failed for %s: %s", case_id, error)
        if feedback_rag_service is not None:
            try:
                draft_source = previous
                if previous.status != "preliminary":
                    reconstructed = original_draft_from_bundle(
                        repository.history(case_id),
                        revised.original_ai_draft_id,
                    )
                    if reconstructed is not None:
                        draft_source = reconstructed
                feedback_rag_service.index_signoff(draft_source, revised, decision)
            except Exception as error:
                LOGGER.warning("Derived feedback RAG indexing failed for %s: %s", case_id, error)
        return revised

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "jipiti.api:app",
        host=os.getenv("JIPITI_HOST", "127.0.0.1"),
        port=int(os.getenv("JIPITI_PORT", "8050")),
    )
