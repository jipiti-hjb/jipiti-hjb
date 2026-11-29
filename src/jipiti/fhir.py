"""FHIR R4 resource mapping and HTTP gateway.

IRIS FHIR is canonical. There are no custom clinical SQL shadow tables or in-place writes to
clinician-owned assessments; every amendment is a new resource with `replaces` + Provenance.
"""

from __future__ import annotations

import base64
import hashlib
import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from .models import (
    DecisionVerdict,
    EventReview,
    Finding,
    FindingKind,
    ModelProvenance,
    QualityAssessment,
    validate_fhir_id,
    validate_grade_support,
)

ANCHOR = datetime(2024, 1, 1, 8, tzinfo=UTC)
CASE_SYSTEM = "urn:jipiti:case"
QUALITY_SYSTEM = "urn:jipiti:quality"
CD_SYSTEM = "urn:jipiti:clavien-dindo"
FINDING_SYSTEM = "urn:jipiti:finding"


def model_extensions(provenance: ModelProvenance) -> list[dict[str, Any]]:
    """Model identity as extensions, shared by the Device and the Composition."""
    items = [
        {"url": "urn:jipiti:model-id", "valueString": provenance.model_id},
        {"url": "urn:jipiti:model-provider", "valueString": provenance.provider},
        {"url": "urn:jipiti:prompt-fingerprint", "valueString": provenance.prompt_fingerprint},
    ]
    if provenance.decision_model_id:
        items.append({"url": "urn:jipiti:decision-model-id", "valueString": provenance.decision_model_id})
    if provenance.structured_output:
        items.append({"url": "urn:jipiti:structured-output", "valueString": provenance.structured_output})
    if provenance.endpoint:
        items.append({"url": "urn:jipiti:model-endpoint", "valueString": provenance.endpoint})
    return items


def resource_id(*parts: str) -> str:
    raw = "-".join(str(part) for part in parts)
    safe = re.sub(r"[^A-Za-z0-9.-]", "-", raw).strip("-") or "resource"
    if len(safe) <= 64:
        return safe
    return safe[:43].rstrip("-.") + "-" + hashlib.sha256(raw.encode()).hexdigest()[:20]


def fhir_datetime(day_offset: int, hour_offset: float | None = None, *, anchor_hour: float = 8.0) -> str:
    """Build a timestamp from the case anchor, compensating for a non-08:00 operation start."""
    anchor = ANCHOR + timedelta(hours=anchor_hour - ANCHOR.hour)
    instant = (
        anchor + timedelta(hours=hour_offset)
        if hour_offset is not None
        else anchor + timedelta(days=day_offset)
    )
    return instant.isoformat().replace("+00:00", "Z")


def utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def build_case_resources(case: Any) -> list[dict[str, Any]]:
    """Reuse the pseudonymous NIS ingestion model, preserving exact document text."""
    case_id = validate_fhir_id(case.episode_id, field="case_id")
    patient_ref = {"reference": f"Patient/{case_id}"}
    encounter_id = resource_id(case_id, "enc")
    encounter_ref = {"reference": f"Encounter/{encounter_id}"}
    gender = "female" if case.sex == "žena" else "male" if case.sex == "muž" else "unknown"
    patient = {
        "resourceType": "Patient",
        "id": case_id,
        "active": True,
        "gender": gender,
        "identifier": [{"system": CASE_SYSTEM, "value": case_id}],
    }
    if case.age is not None:
        patient["extension"] = [{"url": "urn:jipiti:age-at-operation", "valueInteger": case.age}]
    encounter = {
        "resourceType": "Encounter",
        "id": encounter_id,
        "status": "finished",
        "class": {
            "system": "http://terminology.hl7.org/CodeSystem/v3-ActCode",
            "code": "IMP",
            "display": "inpatient encounter",
        },
        "subject": patient_ref,
        "period": {"start": fhir_datetime(case.admit_day), "end": fhir_datetime(case.discharge_day)},
        "diagnosis": [{"condition": {"display": case.diagnosis_code}, "rank": 1}],
    }
    resources = [patient, encounter]
    op_docs = sorted(
        (d for d in case.documents if d.typ_dokumentu == "OPE.Protokol" and d.day_offset <= 0),
        key=lambda d: (d.day_offset, d.hour_offset, d.index),
    )
    titles = case.operation_titles or ["Surgical procedure"]
    for index, doc in enumerate(op_docs):
        resources.append(
            {
                "resourceType": "Procedure",
                "id": resource_id(case_id, "procedure", str(index + 1)),
                "status": "completed",
                "code": {"text": titles[index] if index < len(titles) else titles[-1]},
                "subject": patient_ref,
                "encounter": encounter_ref,
                "performedPeriod": {
                    "start": fhir_datetime(
                        doc.day_offset, doc.hour_offset, anchor_hour=getattr(case, "op_start_hour", 8.0)
                    )
                },
            }
        )
    if not op_docs:
        resources.append(
            {
                "resourceType": "Procedure",
                "id": resource_id(case_id, "procedure", "1"),
                "status": "completed",
                "code": {"text": titles[0]},
                "subject": patient_ref,
                "encounter": encounter_ref,
            }
        )
    for doc in case.documents:
        if not (doc.content or "").strip():
            continue
        validate_fhir_id(doc.doc_id, field="doc_id")
        resources.append(
            {
                "resourceType": "DocumentReference",
                "id": doc.doc_id,
                "status": "current",
                "docStatus": "final",
                "identifier": [{"system": "urn:jipiti:source-document", "value": doc.doc_id}],
                "type": {"text": doc.typ_dokumentu},
                "category": [{"text": doc.reason or "clinical-note"}],
                "subject": patient_ref,
                "date": fhir_datetime(
                    doc.day_offset, doc.hour_offset, anchor_hour=getattr(case, "op_start_hour", 8.0)
                ),
                "description": f"{doc.typ_dokumentu} D{doc.day_offset:+d} ({(doc.note or '')[:60]})",
                "content": [
                    {
                        "attachment": {
                            "contentType": "text/plain; charset=utf-8",
                            "data": base64.b64encode(doc.content.encode("utf-8")).decode("ascii"),
                            "title": f"{doc.typ_dokumentu}-{doc.doc_id}",
                        }
                    }
                ],
                "context": {"encounter": [encounter_ref]},
            }
        )
    return resources


def observation(
    resource_type_id: str, status: str, patient_ref: dict[str, str], code: str, value_key: str, value: Any
) -> dict[str, Any]:
    return {
        "resourceType": "Observation",
        "id": resource_type_id,
        "status": status,
        "code": {"coding": [{"system": QUALITY_SYSTEM, "code": code}]},
        "subject": patient_ref,
        value_key: value,
    }


def evidence_extension(finding: Finding) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for span in finding.evidence:
        nested: list[dict[str, Any]] = []
        if span.grounded:
            nested.append(
                {"url": "document", "valueReference": {"reference": f"DocumentReference/{span.doc_id}"}}
            )
        nested.append({"url": "doc-id", "valueString": span.doc_id})
        nested.append({"url": "text", "valueString": span.text[:4000]})
        if span.char_start is not None:
            nested.append({"url": "char-start", "valueInteger": span.char_start})
        if span.char_end is not None:
            nested.append({"url": "char-end", "valueInteger": span.char_end})
        result.append({"url": "urn:jipiti:evidence-document", "extension": nested})
    return result


def finding_extension(finding: Finding) -> list[dict[str, Any]]:
    return [
        {"url": "urn:jipiti:finding-id", "valueString": finding.finding_id},
        {"url": "urn:jipiti:finding-kind", "valueString": finding.kind.value},
        {"url": "urn:jipiti:finding-why", "valueString": finding.why},
        *(
            [{"url": "urn:jipiti:day-offset", "valueInteger": finding.day_offset}]
            if finding.day_offset is not None
            else []
        ),
    ]


def finding_resource_type(finding: Finding) -> str:
    if finding.kind == FindingKind.DEVIATION:
        return "AdverseEvent"
    if finding.kind == FindingKind.INTERVENTION:
        return "Procedure"
    return "Observation"


def event_review_extension(review: EventReview) -> dict[str, Any]:
    nested: list[dict[str, Any]] = [
        {"url": "event-id", "valueString": review.event_id},
        {"url": "decision", "valueString": review.decision.value},
    ]
    if review.grade is not None:
        nested.append({"url": "grade", "valueString": review.grade.value})
    if review.comment:
        nested.append({"url": "comment", "valueString": review.comment})
    nested.extend(
        [
            {"url": "practitioner", "valueString": review.practitioner},
            {"url": "reviewed-at", "valueDateTime": review.reviewed_at.isoformat()},
        ]
    )
    return {"url": "urn:jipiti:event-review", "extension": nested}


def build_finding_resources(assessment: QualityAssessment) -> list[dict[str, Any]]:
    # model_copy can bypass validators, so re-check grade support at the FHIR boundary.
    validate_grade_support(assessment.grade, assessment.findings)
    comp_id = assessment.assessment_id
    patient_ref = {"reference": f"Patient/{assessment.case_id}"}
    encounter_ref = {"reference": f"Encounter/{resource_id(assessment.case_id, 'enc')}"}
    type_by_finding = {finding.finding_id: finding_resource_type(finding) for finding in assessment.findings}
    resources: list[dict[str, Any]] = []
    for finding in assessment.findings:
        target_extensions = []
        for target in finding.target_finding_ids:
            target_type = type_by_finding.get(target)
            if target_type is None:
                raise ValueError(f"Unknown target finding: {target}")
            target_extensions.append(
                {
                    "url": "urn:jipiti:target-finding",
                    "valueReference": {"reference": f"{target_type}/{resource_id(comp_id, target)}"},
                }
            )
        extensions = finding_extension(finding) + target_extensions + evidence_extension(finding)
        finding_id = resource_id(comp_id, finding.finding_id)
        identifier = [{"system": FINDING_SYSTEM, "value": finding.finding_id}]
        if finding.kind == FindingKind.DEVIATION:
            # R4B models AdverseEvent.identifier as 0..1; Procedure and Observation accept lists.
            resource: dict[str, Any] = {
                "resourceType": "AdverseEvent",
                "id": finding_id,
                "identifier": {"system": FINDING_SYSTEM, "value": finding.finding_id},
                "actuality": "actual",
                "subject": patient_ref,
                "encounter": encounter_ref,
                "date": fhir_datetime(finding.day_offset) if finding.day_offset is not None else utc_now(),
                "recordedDate": utc_now(),
                "event": {"text": finding.content},
                "extension": extensions,
            }
        elif finding.kind == FindingKind.INTERVENTION:
            resource = {
                "resourceType": "Procedure",
                "id": finding_id,
                "identifier": identifier,
                "status": "completed",
                "code": {"text": finding.content},
                "subject": patient_ref,
                "encounter": encounter_ref,
                "extension": extensions,
            }
            if finding.day_offset is not None:
                resource["performedPeriod"] = {"start": fhir_datetime(finding.day_offset)}
        else:
            resource = {
                "resourceType": "Observation",
                "id": finding_id,
                "identifier": identifier,
                "status": assessment.status,
                "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "context-finding"}]},
                "subject": patient_ref,
                "valueString": finding.content,
                "extension": extensions,
            }
            if finding.day_offset is not None:
                resource["effectiveDateTime"] = fhir_datetime(finding.day_offset)
        resources.append(resource)
    return resources


def _decision_components(verdict: DecisionVerdict) -> list[dict[str, Any]]:
    """A typed-decision model's answer as structured components, not prose."""
    components: list[dict[str, Any]] = [
        {
            "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "decision-model-id"}]},
            "valueString": verdict.model_id,
        },
        {
            "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "decision-candidate-set"}]},
            "valueString": ",".join(grade.value for grade in verdict.candidates),
        },
        {
            "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "decision-confidence"}]},
            "valueQuantity": {"value": verdict.confidence},
        },
    ]
    if verdict.choice is not None:
        components.append(
            {
                "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "decision-choice"}]},
                "valueCodeableConcept": {
                    "coding": [{"system": CD_SYSTEM, "code": verdict.choice.value}],
                    "text": verdict.choice.value,
                },
            }
        )
    for grade, probability in sorted(verdict.probabilities.items()):
        components.append(
            {
                "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "decision-probability"}]},
                "extension": [{"url": "urn:jipiti:decision-grade", "valueCode": str(grade)}],
                "valueQuantity": {"value": probability},
            }
        )
    return components


def build_event_resources(assessment: QualityAssessment) -> list[dict[str, Any]]:
    patient_ref = {"reference": f"Patient/{assessment.case_id}"}
    comp_id = assessment.assessment_id
    findings_by_id = {finding.finding_id: finding for finding in assessment.findings}
    resources: list[dict[str, Any]] = []
    for event in assessment.events:
        extensions: list[dict[str, Any]] = [{"url": "urn:jipiti:event-id", "valueString": event.event_id}]
        for finding_id in event.finding_ids:
            finding = findings_by_id.get(finding_id)
            if finding is None:
                raise ValueError(f"Event {event.event_id} references unknown finding {finding_id}")
            if finding.kind == FindingKind.CONTEXT:
                raise ValueError(
                    f"Event {event.event_id} references context finding {finding_id}; "
                    "events only contain deviation and intervention findings"
                )
            extensions.append(
                {
                    "url": "urn:jipiti:event-finding",
                    "valueReference": {
                        "reference": f"{finding_resource_type(finding)}/{resource_id(comp_id, finding_id)}"
                    },
                }
            )
        decision = event.assessment
        components: list[dict[str, Any]] = []
        if decision.grade is not None:
            components.append(
                {
                    "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "clavien-dindo-grade"}]},
                    "valueCodeableConcept": {
                        "coding": [{"system": CD_SYSTEM, "code": decision.grade.value}],
                        "text": decision.grade.value,
                    },
                }
            )
        components.append(
            {
                "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "grade-candidate-set"}]},
                "valueString": ",".join(grade.value for grade in decision.candidate_grades),
            }
        )
        components.append(
            {
                "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "event-why"}]},
                "valueString": decision.why,
            }
        )
        for item in decision.missing_information:
            components.append(
                {
                    "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "missing-information"}]},
                    "valueString": item,
                }
            )
        if decision.decision is not None:
            components.extend(_decision_components(decision.decision))
        resources.append(
            {
                "resourceType": "Observation",
                "id": resource_id(comp_id, "event", event.event_id),
                "status": assessment.status,
                "code": {"coding": [{"system": QUALITY_SYSTEM, "code": "complication-event"}]},
                "subject": patient_ref,
                "extension": extensions,
                "component": components,
            }
        )
    return resources


def build_assessment_resources(assessment: QualityAssessment) -> list[dict[str, Any]]:
    patient_ref = {"reference": f"Patient/{assessment.case_id}"}
    comp_id, status = assessment.assessment_id, assessment.status
    model_provenance = assessment.provenance
    device: list[dict[str, Any]] = []
    if status == "preliminary":
        device_resource: dict[str, Any] = {
            "resourceType": "Device",
            "id": "cdc-ai-pipeline",
            "status": "active",
            "type": {"text": "Surgical Quality Assessment AI pipeline"},
        }
        if model_provenance is not None:
            device_resource["deviceName"] = [{"name": model_provenance.model_id, "type": "model-name"}]
            device_resource["version"] = [{"value": model_provenance.prompt_fingerprint}]
            device_resource["extension"] = model_extensions(model_provenance)
        device = [device_resource]
    extensions: list[dict[str, Any]] = [
        {"url": "urn:jipiti:assessment-version", "valueInteger": assessment.version}
    ]
    if model_provenance is not None:
        # On every version, including the clinician's: it records which model authored the draft.
        extensions.extend(model_extensions(model_provenance))
    comp: dict[str, Any] = {
        "resourceType": "Composition",
        "id": comp_id,
        "status": status,
        "identifier": {"system": CASE_SYSTEM, "value": assessment.case_id},
        "type": {"text": "Surgical Care Quality Assessment"},
        "title": f"Quality Assessment {assessment.case_id} / version {assessment.version}",
        "date": utc_now(),
        "subject": patient_ref,
        "author": [{"reference": assessment.signed_by or "Device/cdc-ai-pipeline"}],
        "extension": extensions,
    }
    if status == "preliminary":
        comp["meta"] = {
            "security": [{"system": "http://terminology.hl7.org/CodeSystem/v3-ActCode", "code": "AIAST"}]
        }
    if assessment.original_ai_draft_id:
        extensions.append(
            {
                "url": "urn:jipiti:original-ai-draft",
                "valueReference": {"reference": f"Composition/{assessment.original_ai_draft_id}"},
            }
        )
    for review in assessment.event_reviews:
        extensions.append(event_review_extension(review))
    if assessment.replaces_assessment_id:
        comp["relatesTo"] = [
            {
                "code": "replaces",
                "targetReference": {"reference": f"Composition/{assessment.replaces_assessment_id}"},
            }
        ]
    if status in ("final", "amended"):
        comp["attester"] = [
            {"mode": "professional", "time": utc_now(), "party": {"reference": assessment.signed_by}}
        ]
        comp["author"] = [{"reference": assessment.signed_by}]

    def coding(value: str) -> dict[str, Any]:
        return {"coding": [{"system": QUALITY_SYSTEM, "code": value}]}

    metrics: list[dict[str, Any]] = []
    if assessment.grade is not None:
        metrics.append(
            observation(
                resource_id(comp_id, "grade"),
                status,
                patient_ref,
                "clavien-dindo-grade",
                "valueCodeableConcept",
                {
                    "coding": [{"system": CD_SYSTEM, "code": assessment.grade.value}],
                    "text": assessment.grade.value,
                },
            )
        )
    metrics.append(
        observation(
            resource_id(comp_id, "traffic"),
            status,
            patient_ref,
            "traffic-light",
            "valueCodeableConcept",
            coding(assessment.traffic_light),
        )
    )
    if assessment.cci is not None:
        metrics.append(
            observation(
                resource_id(comp_id, "cci"),
                status,
                patient_ref,
                "comprehensive-complication-index",
                "valueQuantity",
                {"value": assessment.cci, "unit": "score"},
            )
        )
    metrics.append(
        observation(
            resource_id(comp_id, "explanation"),
            status,
            patient_ref,
            "clinician-explanation-cs",
            "valueString",
            assessment.explanation_cs,
        )
    )
    if assessment.why:
        metrics.append(
            observation(
                resource_id(comp_id, "why"),
                status,
                patient_ref,
                "assessment-why",
                "valueString",
                assessment.why,
            )
        )
    for index, item in enumerate(assessment.missing_information):
        metrics.append(
            observation(
                resource_id(comp_id, "missing", str(index + 1)),
                status,
                patient_ref,
                "missing-information",
                "valueString",
                item,
            )
        )
    if assessment.candidate_set and (len(assessment.candidate_set) > 1 or assessment.grade is None):
        metrics.append(
            observation(
                resource_id(comp_id, "candidates"),
                status,
                patient_ref,
                "grade-candidate-set",
                "valueString",
                ",".join(grade.value for grade in assessment.candidate_set),
            )
        )
    findings = build_finding_resources(assessment)
    event_observations = build_event_resources(assessment)
    evidence_docs = {
        span.doc_id for finding in assessment.findings for span in finding.evidence if span.grounded
    }
    comp["section"] = [
        {
            "title": "Quality metrics",
            "entry": [{"reference": f"Observation/{obs['id']}"} for obs in metrics],
        },
    ]
    if findings:
        comp["section"].append(
            {
                "title": "Findings",
                "entry": [
                    {"reference": f"{resource['resourceType']}/{resource['id']}"} for resource in findings
                ],
            }
        )
    if event_observations:
        comp["section"].append(
            {
                "title": "Events",
                "entry": [
                    {"reference": f"Observation/{observation['id']}"} for observation in event_observations
                ],
            }
        )
    provenance = {
        "resourceType": "Provenance",
        "id": resource_id(comp_id, "provenance"),
        "target": [
            {"reference": f"{r['resourceType']}/{r['id']}"}
            for r in [comp, *metrics, *findings, *event_observations]
        ],
        "recorded": utc_now(),
        "activity": coding("clinician-attestation" if status != "preliminary" else "ai-assessment"),
        "agent": [
            {"type": coding("author"), "who": {"reference": assessment.signed_by or "Device/cdc-ai-pipeline"}}
        ],
    }
    if evidence_docs:
        provenance["entity"] = [
            {"role": "source", "what": {"reference": f"DocumentReference/{doc_id}"}}
            for doc_id in sorted(evidence_docs)
        ]
    return [*device, comp, *metrics, *findings, *event_observations, provenance]


def transaction(resources: Iterable[dict[str, Any]]) -> dict[str, Any]:
    return {
        "resourceType": "Bundle",
        "type": "transaction",
        "entry": [
            {
                "fullUrl": f"urn:uuid:{r['id']}",
                "resource": r,
                "request": {"method": "PUT", "url": f"{r['resourceType']}/{r['id']}"},
            }
            for r in resources
        ],
    }


class IrisFhirGateway:
    """HTTP-only IRIS gateway; credentials are injected and never included in resource content."""

    def __init__(
        self,
        base_url: str,
        *,
        username: str = "",
        password: str = "",
        timeout: float = 60,
        client: httpx.Client | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.client = client or httpx.Client(
            base_url=self.base_url, auth=(username, password) if username else None, timeout=timeout
        )
        self.owns_client = client is None

    def save(self, resources: Iterable[dict[str, Any]]) -> dict[str, Any]:
        response = self.client.post(
            "",
            json=transaction(resources),
            headers={"Content-Type": "application/fhir+json", "Accept": "application/fhir+json"},
        )
        response.raise_for_status()
        return response.json()

    def history(self, case_id: str) -> dict[str, Any]:
        response = self.client.get(
            "/Composition",
            params={
                "identifier": f"{CASE_SYSTEM}|{case_id}",
                "_include": ["Composition:entry", "Composition:author"],
                "_revinclude": "Provenance:target",
            },
            headers={"Accept": "application/fhir+json"},
        )
        response.raise_for_status()
        return response.json()

    def list_case_ids(self) -> list[str]:
        # shortcut: one page of 500 is enough for the demo worklist; paginate when the corpus grows.
        response = self.client.get(
            "/Composition",
            params={"_count": "500", "_elements": "identifier", "_sort": "-date"},
            headers={"Accept": "application/fhir+json"},
        )
        response.raise_for_status()
        case_ids: set[str] = set()
        for entry in response.json().get("entry", []):
            resource = entry.get("resource", {})
            if resource.get("resourceType") != "Composition":
                continue
            identifier = resource.get("identifier") or {}
            value = identifier.get("value")
            if identifier.get("system") == CASE_SYSTEM and value:
                case_ids.add(value)
        return sorted(case_ids)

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


__all__ = [
    "IrisFhirGateway",
    "build_assessment_resources",
    "build_case_resources",
    "build_event_resources",
    "build_finding_resources",
    "fhir_datetime",
    "resource_id",
    "transaction",
    "utc_now",
]
