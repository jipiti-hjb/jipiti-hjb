"""HTTP API boundary for the future frontend. Demo personas are not production authentication."""

from __future__ import annotations
from contextlib import asynccontextmanager
import logging
import os
import re
from typing import Any, Callable

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .ai_review import AIConfig, AIReviewRequest, AIReviewService
from .service import AssessmentService, ClinicianSignOff, revise_assessment
from .store import AssessmentRepository, InMemoryFhirRepository, IrisFhirRepository
from .vector_service import CaseVectorService

logger = logging.getLogger(__name__)


def _default_vector_service() -> CaseVectorService | None:
    if os.getenv("JIPITI_VECTOR_ENABLED", "").strip() not in {"1", "true", "yes"}:
        return None
    from .similarity import LocalE5Embedder
    from .vector_store import IrisVectorStore, IrisVectorConfig
    config = IrisVectorConfig(
        host=os.getenv("IRIS_HOST", "localhost"),
        port=int(os.getenv("IRIS_PORT", "1972")),
        namespace=os.getenv("IRIS_NAMESPACE", "FHIRSERVER"),
        username=os.getenv("IRIS_USERNAME", os.getenv("JIPITI_FHIR_USER", "SuperUser")),
        password=os.getenv("IRIS_PASSWORD", os.getenv("JIPITI_FHIR_PASSWORD", "")),
    )
    store = IrisVectorStore(config)
    store.ensure_schema()
    return CaseVectorService(
        embedder=LocalE5Embedder(cache_dir=os.getenv("FASTEMBED_CACHE_PATH")),
        store=store,
    )


def _default_repository() -> tuple[AssessmentRepository, httpx.Client | None]:
    url = os.getenv("JIPITI_FHIR_URL", "").strip()
    if not url:
        return InMemoryFhirRepository(), None
    client = httpx.Client(
        base_url=url,
        auth=(os.environ["JIPITI_FHIR_USER"], os.environ["JIPITI_FHIR_PASSWORD"]) if os.getenv("JIPITI_FHIR_USER") else None,
        timeout=float(os.getenv("JIPITI_FHIR_TIMEOUT_SECONDS", "60")),
    )
    return IrisFhirRepository(client), client


def create_app(*, repository: AssessmentRepository | None = None, parser: Callable[..., Any] | None = None, vector_service: CaseVectorService | None = None, ai_service: AIReviewService | None = None) -> FastAPI:
    client = None
    if repository is None:
        repository, client = _default_repository()
    if vector_service is None:
        vector_service = _default_vector_service()
    if ai_service is None:
        ai_service = AIReviewService(config=AIConfig.from_env())
    parse_fn = parser

    @asynccontextmanager
    async def lifespan(_app):
        yield
        if client is not None:
            client.close()

    application = FastAPI(
        title="Jipiti Surgical Quality Assessment",
        version="0.1.0",
        description="Backend core; all assessments persist as FHIR R4 with immutable clinician provenance. Demo practitioner identifiers are not authentication.",
        lifespan=lifespan,
    )
    application.state.repository = repository
    application.state.vector_service = vector_service
    application.state.ai_service = ai_service
    origins = [
        origin.strip()
        for origin in os.getenv("JIPITI_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3050,http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174").split(",")
        if origin.strip()
    ]
    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(LookupError)
    async def missing(_request, error):
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @application.exception_handler(ValueError)
    async def invalid(_request, error):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @application.get("/health")
    def health():
        vector_status: dict[str, Any] = {"enabled": vector_service is not None}
        if vector_service is not None:
            try:
                vector_status["indexed_cases"] = vector_service.count()
            except Exception as error:  # health must report, not crash
                vector_status["error"] = str(error)
        return {
            "status": "ok", "repository": type(repository).__name__,
            "extraction": "deterministic-local-reference", "calibration": "not-configured",
            "persistence": "FHIR R4 resources" if isinstance(repository, IrisFhirRepository) else "in-memory FHIR resources (non-production)",
            "vectors": vector_status,
            "ai": {
                "configured": ai_service.config.configured,
                "models": list(ai_service.config.default_models),
            },
        }

    @application.post("/api/v1/cases/assess")
    async def assess(request: Request):
        nonlocal parse_fn
        payload = await request.body()
        if not payload.strip():
            raise ValueError("Prázdné XML tělo požadavku.")
        if parse_fn is None:
            from .ingestion import parse_case_xml
            parse_fn = parse_case_xml
        case_id = request.headers.get("X-Case-ID")
        if case_id and not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", case_id):
            raise ValueError("X-Case-ID musí být platný FHIR/Patient identifikátor.")
        case = parse_fn(payload, case_id=case_id) if case_id else parse_fn(payload)
        assessment = AssessmentService().assess(case)
        repository.save_assessment(case, assessment)
        if vector_service is not None:
            try:
                vector_service.index_case(case, assessment)
            except Exception as error:
                logger.warning("Derived vector indexing failed for %s: %s", case.episode_id, error)
        return assessment

    @application.get("/api/v1/cases/{case_id}")
    def current_assessment(case_id: str):
        return repository.get_assessment(case_id)

    @application.get("/api/v1/cases/{case_id}/context")
    def case_context(case_id: str):
        return repository.get_case_context(case_id)

    @application.get("/api/v1/ai/config")
    def ai_config():
        return {
            "configured": ai_service.config.configured,
            "default_models": list(ai_service.config.default_models),
            "max_models": 4,
            "note_cs": (
                "Model pouze navrhuje označení nálezů jako druhé čtení. "
                "Clavien-Dindo určuje deterministický engine a klinik."
            ),
        }

    @application.post("/api/v1/cases/{case_id}/ai-review")
    def ai_review(case_id: str, request: AIReviewRequest | None = None):
        decision = request or AIReviewRequest()
        context = repository.get_case_context(case_id)
        assessment = repository.get_assessment(case_id)
        return ai_service.review(
            case_id=case_id,
            context=context,
            assessment=assessment,
            models=decision.models,
            include_baseline=decision.include_baseline,
        )

    @application.get("/api/v1/cases/{case_id}/history")
    def history(case_id: str):
        return repository.history(case_id)

    @application.get("/api/v1/cases/{case_id}/similar")
    def similar(case_id: str, k: int = Query(default=5, ge=1, le=50)):
        if vector_service is None:
            return JSONResponse(status_code=503, content={"detail": "IRIS vector cache is not configured."})
        return {"case_id": case_id, "k": k, "items": vector_service.similar(case_id, k)}

    @application.post("/api/v1/cases/{case_id}/sign-off")
    def signoff(case_id: str, decision: ClinicianSignOff):
        previous = repository.get_assessment(case_id)
        revised = revise_assessment(previous, decision)
        repository.save_assessment(None, revised)
        if vector_service is not None and hasattr(vector_service, "update_metadata"):
            try:
                vector_service.update_metadata(case_id, revised.grade.value, revised.cci)
            except Exception as error:
                logger.warning("Derived vector metadata refresh failed for %s: %s", case_id, error)
        return revised

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("jipiti.api:app", host=os.getenv("JIPITI_HOST", "127.0.0.1"), port=int(os.getenv("JIPITI_PORT", "8050")))
