"""HTTP API boundary for the future frontend. Demo personas are not production authentication."""

from __future__ import annotations
from contextlib import asynccontextmanager
import os
import re
from typing import Any, Callable

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .service import AssessmentService, ClinicianSignOff, revise_assessment
from .store import AssessmentRepository, InMemoryFhirRepository, IrisFhirRepository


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


def create_app(*, repository: AssessmentRepository | None = None, parser: Callable[..., Any] | None = None) -> FastAPI:
    client = None
    if repository is None:
        repository, client = _default_repository()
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

    @application.exception_handler(LookupError)
    async def missing(_request, error):
        return JSONResponse(status_code=404, content={"detail": str(error)})

    @application.exception_handler(ValueError)
    async def invalid(_request, error):
        return JSONResponse(status_code=422, content={"detail": str(error)})

    @application.get("/health")
    def health():
        service = AssessmentService()
        return {
            "status": "ok", "repository": type(repository).__name__,
            "extraction": "deterministic-local-reference", "calibration": "not-configured",
            "persistence": "FHIR R4 resources" if isinstance(repository, IrisFhirRepository) else "in-memory FHIR resources (non-production)",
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
        return assessment

    @application.get("/api/v1/cases/{case_id}")
    def current_assessment(case_id: str):
        return repository.get_assessment(case_id)

    @application.get("/api/v1/cases/{case_id}/history")
    def history(case_id: str):
        return repository.history(case_id)

    @application.post("/api/v1/cases/{case_id}/sign-off")
    def signoff(case_id: str, decision: ClinicianSignOff):
        previous = repository.get_assessment(case_id)
        revised = revise_assessment(previous, decision)
        repository.save_assessment(None, revised)
        return revised

    return application


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("jipiti.api:app", host=os.getenv("JIPITI_HOST", "127.0.0.1"), port=int(os.getenv("JIPITI_PORT", "8050")))
