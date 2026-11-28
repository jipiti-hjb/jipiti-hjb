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
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .decision import (
    DecisionModel,
    DecisionModelError,
    DecisionModelUnavailable,
    PydanticAIDecisionModel,
)
from .extraction import EvidenceError
from .models import validate_fhir_id
from .service import AssessmentService, ClinicianSignOff, revise_assessment
from .store import (
    AssessmentCorrupt,
    AssessmentNotFound,
    AssessmentRepository,
    InMemoryFhirRepository,
    IrisFhirRepository,
)

LOGGER = logging.getLogger(__name__)
MAX_XML_BYTES = 10 * 1024 * 1024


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
) -> FastAPI:
    client = None
    if repository is None:
        repository, client = _default_repository()
    if decision_model is None:
        decision_model = PydanticAIDecisionModel.from_env()
    service = AssessmentService(decision_model=decision_model)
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

    @application.exception_handler(AssessmentNotFound)
    async def missing(_request, error):
        return JSONResponse(status_code=404, content={"detail": "Quality Assessment not found."})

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
        return {
            "status": "ok",
            "repository": type(repository).__name__,
            "decision_model": getattr(decision_model, "name", "not-configured"),
            "calibration": "not-configured",
            "persistence": "FHIR R4 resources"
            if isinstance(repository, IrisFhirRepository)
            else "in-memory FHIR resources (non-production)",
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
        await run_in_threadpool(repository.save_assessment, case, assessment)
        return assessment

    @application.get("/api/v1/cases/{case_id}")
    def current_assessment(case_id: str):
        validate_fhir_id(case_id, field="case_id")
        return repository.get_assessment(case_id)

    @application.get("/api/v1/cases/{case_id}/history")
    def history(case_id: str):
        validate_fhir_id(case_id, field="case_id")
        return repository.history(case_id)

    @application.post("/api/v1/cases/{case_id}/sign-off")
    def signoff(case_id: str, decision: ClinicianSignOff):
        validate_fhir_id(case_id, field="case_id")
        previous = repository.get_assessment(case_id)
        revised = revise_assessment(previous, decision)
        repository.save_assessment(None, revised)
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
