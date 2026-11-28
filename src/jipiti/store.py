"""FHIR-only repositories, including reconstruction needed by clinician sign-off."""

from __future__ import annotations
import base64
from copy import deepcopy
from datetime import datetime
import re
from typing import Any, Protocol

import httpx

from .fhir import ANCHOR, CASE_SYSTEM, IrisFhirGateway, build_assessment_resources, build_case_resources
from .models import (
    CDGrade, ComplicationEvent, Deviation, EvidenceSpan, Intervention, QualityAssessment,
)


def extension(resource: dict[str, Any], url: str) -> dict[str, Any] | None:
    return next((item for item in resource.get("extension", []) if item.get("url") == url), None)


def assessment_from_bundle(bundle: dict[str, Any]) -> QualityAssessment:
    resources = [entry["resource"] for entry in bundle.get("entry", []) if "resource" in entry]
    compositions = [r for r in resources if r.get("resourceType") == "Composition" and r.get("identifier", {}).get("system") == CASE_SYSTEM]
    if not compositions:
        raise LookupError("Quality Assessment not found.")
    def version(composition):
        item = extension(composition, "urn:jipiti:assessment-version") or {}
        return item.get("valueInteger", 1)
    composition = max(compositions, key=version)
    linked_resources = {
        entry["reference"]
        for section in composition.get("section", [])
        for entry in section.get("entry", [])
    }
    observations = {}
    for resource in resources:
        if resource.get("resourceType") != "Observation" or f"Observation/{resource['id']}" not in linked_resources:
            continue
        for coding in resource.get("code", {}).get("coding", []):
            observations[coding.get("code")] = resource

    def value_code(code):
        return observations[code].get("valueCodeableConcept", {}).get("coding", [{}])[0].get("code")

    grade = CDGrade(value_code("clavien-dindo-grade"))
    candidates = (CDGrade(value.strip()) for value in observations["grade-candidate-set"]["valueString"].split(",")) if "grade-candidate-set" in observations else (grade,)
    original = extension(composition, "urn:jipiti:original-ai-draft")
    replacement = (composition.get("relatesTo") or [{}])[0].get("targetReference", {}).get("reference")
    events = []
    for resource in resources:
        if resource.get("resourceType") != "AdverseEvent" or f"AdverseEvent/{resource['id']}" not in linked_resources:
            continue
        grade = CDGrade(resource["severity"]["coding"][0]["code"])
        day = (extension(resource, "urn:jipiti:day-offset") or {}).get("valueInteger", 0)
        candidate_text = (extension(resource, "urn:jipiti:candidate-set") or {}).get("valueString", grade.value)
        interventions = []
        for item in resource.get("extension", []):
            if item.get("url") != "urn:jipiti:intervention":
                continue
            fields = {nested["url"]: nested for nested in item.get("extension", [])}
            interventions.append(Intervention(
                description=fields["description"]["valueString"], category=fields["category"]["valueString"],
                anesthesia=fields.get("anesthesia", {}).get("valueString", "NONE"),
                organ_systems=fields.get("organ-systems", {}).get("valueInteger", 0),
            ))
        evidence = []
        for item in resource.get("extension", []):
            if item.get("url") != "urn:jipiti:evidence-document":
                continue
            fields = {nested["url"]: nested for nested in item.get("extension", [])}
            reference = fields["document"].get("valueReference", {}).get("reference", "")
            evidence.append(EvidenceSpan(
                doc_id=reference.split("/")[-1], text=fields["text"]["valueString"],
                char_start=fields.get("char-start", {}).get("valueInteger"),
                char_end=fields.get("char-end", {}).get("valueInteger"),
            ))
        if not evidence:
            evidence = [EvidenceSpan(doc_id="unknown", text="Událost obnovena z FHIR bez navázané citace.")]
        event_id = resource.get("identifier", {}).get("value", resource["id"])
        events.append(ComplicationEvent(
            event_id=event_id, day_offset=day, deviation=Deviation(description=resource["event"]["text"]),
            interventions=interventions, evidence=evidence, grade=grade,
            candidate_set=tuple(CDGrade(g.strip()) for g in candidate_text.split(",")),
            rule_reason=(extension(resource, "urn:jipiti:rule-reason") or {}).get("valueString", ""),
        ))
    author = composition.get("author", [{}])[0].get("reference")
    return QualityAssessment(
        assessment_id=composition["id"], case_id=composition["identifier"]["value"],
        version=version(composition), status=composition["status"], traffic_light=value_code("traffic-light"),
        explanation_cs=observations.get("clinician-explanation-cs", {}).get("valueString", "Vysvětlení není uloženo"),
        grade=CDGrade(value_code("clavien-dindo-grade")), candidate_set=tuple(candidates),
        cci=float(observations["comprehensive-complication-index"]["valueQuantity"]["value"]),
        events=events, signed_by=None if author == "Device/cdc-ai-pipeline" else author,
        original_ai_draft_id=(original or {}).get("valueReference", {}).get("reference", "").split("/")[-1] or None,
        replaces_assessment_id=replacement.split("/")[-1] if replacement else None,
        correctness_probability=(observations.get("correctness-probability", {}).get("valueQuantity") or {}).get("value"),
        conformal_cluster=observations.get("conformal-cluster", {}).get("valueString"),
    )


def _parse_iso_day_offset(value: str | None) -> tuple[int, str]:
    if not value:
        return 0, ""
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        delta = dt - ANCHOR
        return delta.days, dt.strftime("%H:%M")
    except ValueError:
        return 0, ""


def case_context_from_bundle(case_id: str, bundle: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct source patient, procedure, and clinical documents from FHIR R4 resources."""
    resources = [entry["resource"] for entry in bundle.get("entry", []) if "resource" in entry]
    patient = next((r for r in resources if r.get("resourceType") == "Patient"), None)
    encounter = next((r for r in resources if r.get("resourceType") == "Encounter"), None)
    procedures = [r for r in resources if r.get("resourceType") == "Procedure"]
    doc_refs = [r for r in resources if r.get("resourceType") == "DocumentReference"]

    if patient is None and not doc_refs:
        raise LookupError("Case context not found.")

    gender = (patient or {}).get("gender", "unknown")
    sex = "žena" if gender == "female" else "muž" if gender == "male" else None
    age_ext = extension(patient or {}, "urn:jipiti:age-at-operation") if patient else None
    age = age_ext.get("valueInteger") if age_ext else None

    diagnosis_code = None
    if encounter:
        diag_list = encounter.get("diagnosis") or []
        if diag_list:
            diagnosis_code = (diag_list[0].get("condition") or {}).get("display")

    period = (encounter or {}).get("period") or {}
    admit_day = _parse_iso_day_offset(period.get("start"))[0] if period.get("start") else 0
    discharge_day = _parse_iso_day_offset(period.get("end"))[0] if period.get("end") else 0

    operation_titles = [
        text
        for proc in procedures
        if (text := (proc.get("code") or {}).get("text"))
    ]

    documents = []
    for doc in doc_refs:
        attachment = ((doc.get("content") or [{}])[0]).get("attachment") or {}
        raw_b64 = attachment.get("data") or ""
        try:
            content = base64.b64decode(raw_b64).decode("utf-8") if raw_b64 else ""
        except Exception:
            content = ""
        description = doc.get("description") or ""
        iso_day, time_label = _parse_iso_day_offset(doc.get("date"))
        day_match = re.search(r"\bD([+-]\d+)\b", description)
        day_offset = int(day_match.group(1)) if day_match else iso_day
        documents.append({
            "doc_id": doc["id"],
            "doc_type": (doc.get("type") or {}).get("text") or "ClinicalDocument",
            "day_offset": day_offset,
            "time_label": time_label,
            "date_raw": doc.get("date") or "",
            "description": description,
            "content": content,
        })

    documents.sort(key=lambda d: (d["day_offset"], d["time_label"], d["doc_id"]), reverse=True)
    return {
        "case_id": case_id,
        "sex": sex,
        "age": age,
        "diagnosis_code": diagnosis_code,
        "admit_day": admit_day,
        "discharge_day": discharge_day,
        "operation_titles": operation_titles,
        "documents": documents,
    }


class AssessmentRepository(Protocol):
    def save_assessment(self, case: Any | None, assessment: QualityAssessment) -> None: ...
    def get_assessment(self, case_id: str) -> QualityAssessment: ...
    def history(self, case_id: str) -> dict[str, Any]: ...
    def get_case_context(self, case_id: str) -> dict[str, Any]: ...


class InMemoryFhirRepository:
    """Test/development repository whose canonical state is FHIR resources, not a second model."""

    def __init__(self):
        self.resources: dict[tuple[str, str], dict[str, Any]] = {}

    def save_assessment(self, case: Any | None, assessment: QualityAssessment) -> None:
        resources = build_assessment_resources(assessment)
        if case is not None:
            resources = build_case_resources(case) + resources
        for resource in resources:
            self.resources[(resource["resourceType"], resource["id"])] = deepcopy(resource)

    def history(self, case_id: str) -> dict[str, Any]:
        compositions = [r for (rtype, _), r in self.resources.items() if rtype == "Composition" and r.get("identifier", {}).get("value") == case_id]
        if not compositions:
            raise LookupError("Quality Assessment not found.")
        references = {("Composition", comp["id"]) for comp in compositions}
        for composition in compositions:
            for section in composition.get("section", []):
                for entry in section.get("entry", []):
                    rtype, rid = entry["reference"].split("/", 1)
                    references.add((rtype, rid))
        def include_reference(reference):
            if not reference:
                return
            parts = reference.split("/", 1)
            if len(parts) == 2 and tuple(parts) in self.resources:
                references.add(tuple(parts))
        for composition in compositions:
            for author in composition.get("author", []):
                include_reference(author.get("reference"))
        for (rtype, rid), resource in self.resources.items():
            if rtype == "Provenance" and any(tuple(target["reference"].split("/", 1)) in references for target in resource.get("target", [])):
                references.add((rtype, rid))
                for agent in resource.get("agent", []):
                    include_reference(agent.get("who", {}).get("reference"))
        return {"resourceType": "Bundle", "type": "searchset", "entry": [
            {"resource": deepcopy(self.resources[key])} for key in sorted(references)
        ]}

    def get_assessment(self, case_id: str) -> QualityAssessment:
        return assessment_from_bundle(self.history(case_id))

    def get_case_context(self, case_id: str) -> dict[str, Any]:
        patient_ref = f"Patient/{case_id}"
        entries: list[dict[str, Any]] = []
        for (rtype, rid), resource in sorted(self.resources.items()):
            if rtype == "Patient" and rid == case_id:
                entries.append({"resource": deepcopy(resource)})
            elif rtype in ("Encounter", "Procedure", "DocumentReference") and (resource.get("subject") or {}).get("reference") == patient_ref:
                entries.append({"resource": deepcopy(resource)})
        return case_context_from_bundle(case_id, {"resourceType": "Bundle", "type": "searchset", "entry": entries})


class IrisFhirRepository:
    def __init__(self, client: httpx.Client):
        self.gateway = IrisFhirGateway(client.base_url.__str__(), client=client)

    def save_assessment(self, case: Any | None, assessment: QualityAssessment) -> None:
        resources = build_assessment_resources(assessment)
        if case is not None:
            resources = build_case_resources(case) + resources
        self.gateway.save(resources)

    def history(self, case_id: str) -> dict[str, Any]:
        return self.gateway.history(case_id)

    def get_assessment(self, case_id: str) -> QualityAssessment:
        return assessment_from_bundle(self.history(case_id))

    def get_case_context(self, case_id: str) -> dict[str, Any]:
        return case_context_from_bundle(case_id, self.gateway.case_context(case_id))


__all__ = [
    "AssessmentRepository",
    "InMemoryFhirRepository",
    "IrisFhirRepository",
    "assessment_from_bundle",
    "case_context_from_bundle",
]
