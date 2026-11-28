"""FHIR R4 resource mapping and HTTP gateway.

IRIS FHIR is canonical. There are no custom clinical SQL shadow tables or in-place writes to
clinician-owned assessments; every amendment is a new resource with `replaces` + Provenance.
"""

from __future__ import annotations
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import re
from typing import Any, Iterable

import httpx

from .models import CDGrade, GRADE_RANK, QualityAssessment

ANCHOR = datetime(2024, 1, 1, 8, tzinfo=timezone.utc)
CASE_SYSTEM = "urn:jipiti:case"
QUALITY_SYSTEM = "urn:jipiti:quality"
CD_SYSTEM = "urn:jipiti:clavien-dindo"


def resource_id(*parts: str) -> str:
    raw = "-".join(str(part) for part in parts)
    safe = re.sub(r"[^A-Za-z0-9.-]", "-", raw).strip("-") or "resource"
    if len(safe) <= 64:
        return safe
    return safe[:43].rstrip("-.") + "-" + hashlib.sha256(raw.encode()).hexdigest()[:20]


def fhir_datetime(day_offset: int, hour_offset: float | None = None) -> str:
    instant = ANCHOR + timedelta(hours=hour_offset) if hour_offset is not None else ANCHOR + timedelta(days=day_offset)
    return instant.isoformat().replace("+00:00", "Z")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def build_case_resources(case: Any) -> list[dict[str, Any]]:
    """Reuse the de-identified NIS ingestion model, preserving exact document text."""
    case_id = case.episode_id
    patient_ref = {"reference": f"Patient/{case_id}"}
    encounter_id = resource_id(case_id, "enc")
    encounter_ref = {"reference": f"Encounter/{encounter_id}"}
    gender = "female" if case.sex == "žena" else "male" if case.sex == "muž" else "unknown"
    patient = {
        "resourceType": "Patient", "id": case_id, "active": True, "gender": gender,
        "identifier": [{"system": CASE_SYSTEM, "value": case_id}],
    }
    if case.age is not None:
        patient["extension"] = [{"url": "urn:jipiti:age-at-operation", "valueInteger": case.age}]
    encounter = {
        "resourceType": "Encounter", "id": encounter_id, "status": "finished",
        "class": {"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "IMP", "display": "inpatient encounter"},
        "subject": patient_ref,
        "period": {"start": fhir_datetime(case.admit_day), "end": fhir_datetime(case.discharge_day)},
        "diagnosis": [{"condition": {"display": case.diagnosis_code}, "rank": 1}],
    }
    resources = [patient, encounter]
    op_docs = sorted((d for d in case.documents if d.typ_dokumentu == "OPE.Protokol" and d.day_offset <= 0), key=lambda d: (d.day_offset, d.hour_offset, d.index))
    titles = case.operation_titles or ["Surgical procedure"]
    for index, doc in enumerate(op_docs):
        resources.append({
            "resourceType": "Procedure", "id": resource_id(case_id, "procedure", str(index + 1)),
            "status": "completed", "code": {"text": titles[index] if index < len(titles) else titles[-1]},
            "subject": patient_ref, "encounter": encounter_ref,
            "performedPeriod": {"start": fhir_datetime(doc.day_offset, doc.hour_offset)},
        })
    if not op_docs:
        resources.append({
            "resourceType": "Procedure", "id": resource_id(case_id, "procedure", "1"),
            "status": "completed", "code": {"text": titles[0]}, "subject": patient_ref, "encounter": encounter_ref,
        })
    for doc in case.documents:
        if not (doc.content or "").strip():
            continue
        resources.append({
            "resourceType": "DocumentReference", "id": doc.doc_id, "status": "current", "docStatus": "final",
            "identifier": [{"system": "urn:jipiti:source-document", "value": doc.doc_id}],
            "type": {"text": doc.typ_dokumentu},
            "category": [{"text": doc.reason or "clinical-note"}], "subject": patient_ref,
            "date": fhir_datetime(doc.day_offset, doc.hour_offset),
            "description": f"{doc.typ_dokumentu} D{doc.day_offset:+d} ({(doc.note or '')[:60]})",
            "content": [{"attachment": {
                "contentType": "text/plain; charset=utf-8",
                "data": base64.b64encode(doc.content.encode("utf-8")).decode("ascii"),
                "title": f"{doc.typ_dokumentu}-{doc.doc_id}",
            }}],
            "context": {"encounter": [encounter_ref]},
        })
    return resources


def observation(resource_type_id: str, status: str, patient_ref: dict[str, str], code: str, value_key: str, value: Any) -> dict[str, Any]:
    return {
        "resourceType": "Observation", "id": resource_type_id, "status": status,
        "code": {"coding": [{"system": QUALITY_SYSTEM, "code": code}]},
        "subject": patient_ref, value_key: value,
    }


def build_assessment_resources(assessment: QualityAssessment) -> list[dict[str, Any]]:
    patient_ref = {"reference": f"Patient/{assessment.case_id}"}
    comp_id, status = assessment.assessment_id, assessment.status
    device = [{"resourceType": "Device", "id": "cdc-ai-pipeline", "status": "active", "type": {"text": "Surgical Quality Assessment AI pipeline"}}] if status == "preliminary" else []
    comp: dict[str, Any] = {
        "resourceType": "Composition", "id": comp_id, "status": status,
        "identifier": {"system": CASE_SYSTEM, "value": assessment.case_id},
        "type": {"text": "Surgical Care Quality Assessment"},
        "title": f"Quality Assessment {assessment.case_id} / version {assessment.version}",
        "date": utc_now(), "subject": patient_ref,
        "author": [{"reference": assessment.signed_by or "Device/cdc-ai-pipeline"}],
        "extension": [{"url": "urn:jipiti:assessment-version", "valueInteger": assessment.version}],
    }
    if status == "preliminary":
        comp["meta"] = {"security": [{"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AIAST"}]}
    if assessment.original_ai_draft_id:
        comp["extension"].append({"url": "urn:jipiti:original-ai-draft", "valueReference": {"reference": f"Composition/{assessment.original_ai_draft_id}"}})
    if assessment.replaces_assessment_id:
        comp["relatesTo"] = [{"code": "replaces", "targetReference": {"reference": f"Composition/{assessment.replaces_assessment_id}"}}]
    if status in ("final", "amended"):
        comp["attester"] = [{"mode": "professional", "time": utc_now(), "party": {"reference": assessment.signed_by}}]
        comp["author"] = [{"reference": assessment.signed_by}]
    coding = lambda value: {"coding": [{"system": QUALITY_SYSTEM, "code": value}]}
    grade_obs = observation(resource_id(comp_id, "grade"), status, patient_ref, "clavien-dindo-grade", "valueCodeableConcept", {"coding": [{"system": CD_SYSTEM, "code": assessment.grade.value}], "text": assessment.grade.value})
    traffic_obs = observation(resource_id(comp_id, "traffic"), status, patient_ref, "traffic-light", "valueCodeableConcept", coding(assessment.traffic_light))
    cci_obs = observation(resource_id(comp_id, "cci"), status, patient_ref, "comprehensive-complication-index", "valueQuantity", {"value": assessment.cci, "unit": "score"})
    metrics = [grade_obs, cci_obs, traffic_obs, observation(
        resource_id(comp_id, "explanation"), status, patient_ref,
        "clinician-explanation-cs", "valueString", assessment.explanation_cs,
    )]
    if assessment.correctness_probability is not None:
        metrics.append(observation(resource_id(comp_id, "correctness"), status, patient_ref, "correctness-probability", "valueQuantity", {"value": assessment.correctness_probability}))
    if assessment.conformal_cluster:
        metrics.append(observation(resource_id(comp_id, "conformal"), status, patient_ref, "conformal-cluster", "valueString", assessment.conformal_cluster))
    if len(assessment.candidate_set) > 1:
        metrics.append(observation(resource_id(comp_id, "candidates"), status, patient_ref, "grade-candidate-set", "valueString", ",".join(grade.value for grade in assessment.candidate_set)))
    aevents = []
    evidence_docs = set()
    source_case_ref = {"reference": f"Encounter/{resource_id(assessment.case_id, 'enc')}"}
    for event in assessment.events:
        evidence_docs.update(span.doc_id for span in event.evidence)
        if event.grade is None or GRADE_RANK[event.grade] < GRADE_RANK[CDGrade.I]:
            continue
        aevents.append({
            "resourceType": "AdverseEvent", "id": resource_id(comp_id, event.event_id),
            "identifier": {"system": "urn:jipiti:complication-event", "value": event.event_id},
            "actuality": "actual", "subject": patient_ref, "encounter": source_case_ref,
            "date": fhir_datetime(event.day_offset), "recordedDate": utc_now(),
            "event": {"text": event.deviation.description},
            "severity": {"coding": [{"system": CD_SYSTEM, "code": event.grade.value}], "text": event.grade.value},
            "extension": [
                {"url": "urn:jipiti:day-offset", "valueInteger": event.day_offset},
                {"url": "urn:jipiti:candidate-set", "valueString": ",".join(g.value for g in event.candidate_set)},
                {"url": "urn:jipiti:rule-reason", "valueString": event.rule_reason},
                *[{"url": "urn:jipiti:intervention", "extension": [
                    {"url": "description", "valueString": intervention.description},
                    {"url": "category", "valueString": intervention.category},
                    {"url": "anesthesia", "valueString": intervention.anesthesia},
                    {"url": "organ-systems", "valueInteger": intervention.organ_systems},
                ]} for intervention in event.interventions],
                *[{"url": "urn:jipiti:evidence-document", "extension": [
                    {"url": "document", "valueReference": {"reference": f"DocumentReference/{span.doc_id}"}},
                    {"url": "text", "valueString": span.text[:4000]},
                    *([{"url": "char-start", "valueInteger": span.char_start}] if span.char_start is not None else []),
                    *([{"url": "char-end", "valueInteger": span.char_end}] if span.char_end is not None else []),
                ]} for span in event.evidence],
            ],
        })
    comp["section"] = [
        {"title": "Quality metrics and triage", "entry": [{"reference": f"Observation/{obs['id']}"} for obs in metrics]},
    ]
    if aevents:
        comp["section"].append({"title": "Complication events", "entry": [{"reference": f"AdverseEvent/{event['id']}"} for event in aevents]})
    provenance = {
        "resourceType": "Provenance", "id": resource_id(comp_id, "provenance"),
        "target": [{"reference": f"{r['resourceType']}/{r['id']}"} for r in [comp, *metrics, *aevents]],
        "recorded": utc_now(), "activity": coding("clinician-attestation" if status != "preliminary" else "ai-assessment"),
        "agent": [{"type": coding("author"), "who": {"reference": assessment.signed_by or "Device/cdc-ai-pipeline"}}],
    }
    if evidence_docs:
        provenance["entity"] = [{"role": "source", "what": {"reference": f"DocumentReference/{doc_id}"}} for doc_id in sorted(evidence_docs)]
    return [*device, comp, *metrics, *aevents, provenance]


def transaction(resources: Iterable[dict[str, Any]]) -> dict[str, Any]:
    return {"resourceType": "Bundle", "type": "transaction", "entry": [
        {"fullUrl": f"urn:uuid:{r['id']}", "resource": r, "request": {"method": "PUT", "url": f"{r['resourceType']}/{r['id']}"}}
        for r in resources
    ]}


class IrisFhirGateway:
    """HTTP-only IRIS gateway; credentials are injected and never included in resource content."""

    def __init__(self, base_url: str, *, username: str = "", password: str = "", timeout: float = 60, client: httpx.Client | None = None):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(base_url=self.base_url, auth=(username, password) if username else None, timeout=timeout)
        self.owns_client = client is None

    def save(self, resources: Iterable[dict[str, Any]]) -> dict[str, Any]:
        response = self.client.post("", json=transaction(resources), headers={"Content-Type": "application/fhir+json", "Accept": "application/fhir+json"})
        response.raise_for_status()
        return response.json()

    def history(self, case_id: str) -> dict[str, Any]:
        response = self.client.get("/Composition", params={
            "identifier": f"{CASE_SYSTEM}|{case_id}", "_include": ["Composition:entry", "Composition:author"], "_revinclude": "Provenance:target",
        }, headers={"Accept": "application/fhir+json"})
        response.raise_for_status()
        return response.json()

    def case_context(self, case_id: str) -> dict[str, Any]:
        entries: list[dict[str, Any]] = []
        headers = {"Accept": "application/fhir+json"}
        patient_resp = self.client.get(f"/Patient/{case_id}", headers=headers)
        if patient_resp.status_code == 404:
            raise LookupError("Case not found.")
        patient_resp.raise_for_status()
        entries.append({"resource": patient_resp.json()})
        for resource_type in ("Encounter", "Procedure", "DocumentReference"):
            resp = self.client.get(
                f"/{resource_type}",
                params={"patient": f"Patient/{case_id}", "_count": "200"},
                headers=headers,
            )
            resp.raise_for_status()
            bundle = resp.json()
            for item in bundle.get("entry", []):
                if "resource" in item:
                    entries.append({"resource": item["resource"]})
        return {"resourceType": "Bundle", "type": "searchset", "entry": entries}

    def close(self) -> None:
        if self.owns_client:
            self.client.close()


__all__ = ["IrisFhirGateway", "build_assessment_resources", "build_case_resources", "fhir_datetime", "resource_id", "transaction", "utc_now"]
