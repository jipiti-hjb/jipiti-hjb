"""FHIR-only repositories, including reconstruction needed by clinician sign-off."""

from __future__ import annotations

import base64
import binascii
import re
from copy import deepcopy
from datetime import datetime
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from .fhir import ANCHOR, CASE_SYSTEM, IrisFhirGateway, build_assessment_resources, build_case_resources
from .models import (
    CDGrade,
    EvidenceSpan,
    Finding,
    FindingKind,
    FindingReview,
    FindingReviewDecision,
    FindingTriage,
    QualityAssessment,
)


class AssessmentNotFound(LookupError):
    """No Quality Assessment exists for the requested case."""


class CaseContextNotFound(LookupError):
    """No source case context exists for the requested case."""


class AssessmentCorrupt(ValueError):
    """The stored FHIR resources do not form a valid Quality Assessment."""


def extension(resource: dict[str, Any], url: str) -> dict[str, Any] | None:
    return next((item for item in resource.get("extension", []) if item.get("url") == url), None)


def extension_value(resource: dict[str, Any], url: str, key: str = "valueString", default: Any = None) -> Any:
    item = extension(resource, url)
    return item.get(key, default) if item else default


def assessment_from_bundle(bundle: dict[str, Any]) -> QualityAssessment:
    try:
        return _assessment_from_bundle(bundle)
    except (AssessmentNotFound, AssessmentCorrupt):
        raise
    except (KeyError, IndexError, TypeError, ValidationError) as error:
        raise AssessmentCorrupt("Malformed Quality Assessment FHIR bundle.") from error


def _assessment_from_bundle(bundle: dict[str, Any]) -> QualityAssessment:
    resources = [entry["resource"] for entry in bundle.get("entry", []) if "resource" in entry]
    compositions = [
        r
        for r in resources
        if r.get("resourceType") == "Composition" and r.get("identifier", {}).get("system") == CASE_SYSTEM
    ]
    if not compositions:
        raise AssessmentNotFound("Quality Assessment not found.")

    def version(composition):
        item = extension(composition, "urn:jipiti:assessment-version") or {}
        return item.get("valueInteger", 1)

    def updated(composition):
        return composition.get("date") or ""

    composition = max(compositions, key=lambda item: (version(item), updated(item)))
    linked_resources = {
        entry["reference"] for section in composition.get("section", []) for entry in section.get("entry", [])
    }
    observations: dict[str, list[dict[str, Any]]] = {}
    for resource in resources:
        if (
            resource.get("resourceType") != "Observation"
            or f"Observation/{resource['id']}" not in linked_resources
        ):
            continue
        for coding in resource.get("code", {}).get("coding", []):
            observations.setdefault(coding.get("code"), []).append(resource)

    def first(code: str) -> dict[str, Any] | None:
        return next(iter(observations.get(code, [])), None)

    def value_code(code: str) -> str | None:
        item = first(code)
        if item is None:
            return None
        try:
            return item["valueCodeableConcept"]["coding"][0]["code"]
        except (KeyError, IndexError, TypeError) as error:
            raise AssessmentCorrupt(f"Observation {code!r} has no valid coded value.") from error

    grade_value = value_code("clavien-dindo-grade")
    grade = CDGrade(grade_value) if grade_value is not None else None
    candidate_observation = first("grade-candidate-set")
    if candidate_observation is not None:
        candidates = tuple(
            CDGrade(value.strip()) for value in candidate_observation["valueString"].split(",")
        )
    else:
        candidates = (grade,) if grade is not None else ()
    cci_observation = first("comprehensive-complication-index")
    cci_value = float(cci_observation["valueQuantity"]["value"]) if cci_observation else None
    missing = [item["valueString"] for item in observations.get("missing-information", [])]

    resource_by_ref = {f"{resource['resourceType']}/{resource['id']}": resource for resource in resources}
    finding_refs = [
        entry["reference"]
        for section in composition.get("section", [])
        if section.get("title") == "Findings"
        for entry in section.get("entry", [])
    ]
    finding_id_by_ref: dict[str, str] = {}
    for reference in finding_refs:
        resource = resource_by_ref.get(reference)
        if resource is None:
            continue
        value = extension_value(resource, "urn:jipiti:finding-id")
        if value:
            finding_id_by_ref[reference] = value
    findings: list[Finding] = []
    for reference in finding_refs:
        resource = resource_by_ref.get(reference)
        if resource is None:
            raise AssessmentCorrupt(f"FHIR bundle is missing finding resource {reference}.")
        kind_value = extension_value(resource, "urn:jipiti:finding-kind")
        finding_id = extension_value(resource, "urn:jipiti:finding-id")
        if kind_value is None or not finding_id:
            raise AssessmentCorrupt(f"Finding {reference} lacks its kind or id extension.")
        if resource.get("resourceType") == "AdverseEvent":
            content = resource.get("event", {}).get("text", "")
        elif resource.get("resourceType") == "Procedure":
            content = resource.get("code", {}).get("text", "")
        else:
            content = resource.get("valueString", "")
        why = extension_value(resource, "urn:jipiti:finding-why")
        if not content or not why:
            raise AssessmentCorrupt(f"Finding {reference} lacks content or reasoning.")
        triage_value = extension_value(resource, "urn:jipiti:finding-triage", default="yellow")
        try:
            triage = FindingTriage(triage_value)
        except ValueError as error:
            raise AssessmentCorrupt(f"Finding {reference} has an unknown triage value.") from error
        targets = []
        for item in resource.get("extension", []):
            if item.get("url") != "urn:jipiti:target-finding":
                continue
            target_reference = item.get("valueReference", {}).get("reference", "")
            if target_reference not in finding_id_by_ref:
                raise AssessmentCorrupt(f"Finding {reference} targets unknown finding {target_reference}.")
            targets.append(finding_id_by_ref[target_reference])
        evidence = []
        for item in resource.get("extension", []):
            if item.get("url") != "urn:jipiti:evidence-document":
                continue
            fields = {nested["url"]: nested for nested in item.get("extension", [])}
            document = fields.get("document", {}).get("valueReference", {}).get("reference", "")
            doc_id = fields.get("doc-id", {}).get("valueString") or document.split("/")[-1]
            if not doc_id:
                raise AssessmentCorrupt(f"Finding {reference} has evidence without a document id.")
            evidence.append(
                EvidenceSpan(
                    doc_id=doc_id,
                    text=fields.get("text", {}).get("valueString", ""),
                    char_start=fields.get("char-start", {}).get("valueInteger"),
                    char_end=fields.get("char-end", {}).get("valueInteger"),
                )
            )
        if not evidence:
            raise AssessmentCorrupt(f"Finding {reference} has no evidence extension.")
        findings.append(
            Finding(
                finding_id=finding_id,
                kind=FindingKind(kind_value),
                content=content,
                why=why,
                day_offset=extension_value(resource, "urn:jipiti:day-offset", "valueInteger"),
                triage=triage,
                evidence=evidence,
                target_finding_ids=targets,
            )
        )

    reviews: list[FindingReview] = []
    for item in composition.get("extension", []):
        if item.get("url") != "urn:jipiti:finding-review":
            continue
        fields = {nested["url"]: nested for nested in item.get("extension", [])}
        finding_id = fields.get("finding-id", {}).get("valueString")
        decision_value = fields.get("decision", {}).get("valueString")
        practitioner = fields.get("practitioner", {}).get("valueString")
        reviewed_at_value = fields.get("reviewed-at", {}).get("valueDateTime")
        if not finding_id or not decision_value or not practitioner or not reviewed_at_value:
            raise AssessmentCorrupt("Clinician review extension is incomplete.")
        try:
            reviews.append(
                FindingReview(
                    finding_id=finding_id,
                    decision=FindingReviewDecision(decision_value),
                    comment=fields.get("comment", {}).get("valueString", ""),
                    practitioner=practitioner,
                    reviewed_at=datetime.fromisoformat(reviewed_at_value),
                )
            )
        except (ValueError, ValidationError) as error:
            raise AssessmentCorrupt("Clinician review extension is invalid.") from error

    author = (composition.get("author") or [{}])[0].get("reference")
    original = extension(composition, "urn:jipiti:original-ai-draft")
    replacement = (composition.get("relatesTo") or [{}])[0].get("targetReference", {}).get("reference")
    traffic_light_value = value_code("traffic-light")
    if traffic_light_value not in ("Green", "Yellow", "Red"):
        raise AssessmentCorrupt("FHIR bundle has no valid traffic-light observation.")
    return QualityAssessment(
        assessment_id=composition["id"],
        case_id=composition["identifier"]["value"],
        version=version(composition),
        status=composition["status"],
        traffic_light=traffic_light_value,
        explanation_cs=(first("clinician-explanation-cs") or {}).get(
            "valueString", "Vysvětlení není uloženo"
        ),
        grade=grade,
        candidate_set=candidates,
        cci=cci_value,
        findings=findings,
        why=(first("assessment-why") or {}).get("valueString", ""),
        missing_information=missing,
        finding_reviews=reviews,
        signed_by=None if author == "Device/cdc-ai-pipeline" else author,
        original_ai_draft_id=(original or {}).get("valueReference", {}).get("reference", "").split("/")[-1]
        or None,
        replaces_assessment_id=replacement.split("/")[-1] if replacement else None,
    )


def _parse_iso_day_offset(value: str | None) -> tuple[int, str]:
    if not value:
        return 0, ""
    try:
        dt = datetime.fromisoformat(value)
        delta = dt - ANCHOR
        return delta.days, dt.strftime("%H:%M")
    except ValueError:
        return 0, ""


def case_context_from_bundle(case_id: str, bundle: dict[str, Any]) -> dict[str, Any]:
    """Reconstruct source patient, procedure, and clinical documents from FHIR R4 resources."""
    resources = [entry["resource"] for entry in bundle.get("entry", []) if "resource" in entry]
    patient = next((r for r in resources if r.get("resourceType") == "Patient"), None)
    encounter = next((r for r in resources if r.get("resourceType") == "Encounter"), None)
    procedures = [
        r
        for r in resources
        if r.get("resourceType") == "Procedure"
        and not any(
            extension_item.get("url") == "urn:jipiti:finding-kind"
            for extension_item in r.get("extension", [])
        )
    ]
    doc_refs = [r for r in resources if r.get("resourceType") == "DocumentReference"]

    if patient is None and not doc_refs:
        raise CaseContextNotFound("Case context not found.")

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

    operation_titles = [text for proc in procedures if (text := (proc.get("code") or {}).get("text"))]

    documents = []
    for doc in doc_refs:
        attachment = ((doc.get("content") or [{}])[0]).get("attachment") or {}
        raw_b64 = attachment.get("data") or ""
        try:
            content = base64.b64decode(raw_b64).decode("utf-8") if raw_b64 else ""
        except (binascii.Error, UnicodeDecodeError):
            content = ""
        description = doc.get("description") or ""
        iso_day, time_label = _parse_iso_day_offset(doc.get("date"))
        day_match = re.search(r"\bD([+-]\d+)\b", description)
        day_offset = int(day_match.group(1)) if day_match else iso_day
        documents.append(
            {
                "doc_id": doc["id"],
                "doc_type": (doc.get("type") or {}).get("text") or "ClinicalDocument",
                "day_offset": day_offset,
                "time_label": time_label,
                "date_raw": doc.get("date") or "",
                "description": description,
                "content": content,
            }
        )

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
    def list_assessments(self) -> list[QualityAssessment]: ...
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
        compositions = [
            r
            for (rtype, _), r in self.resources.items()
            if rtype == "Composition" and r.get("identifier", {}).get("value") == case_id
        ]
        if not compositions:
            raise AssessmentNotFound("Quality Assessment not found.")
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
            if rtype == "Provenance" and any(
                tuple(target["reference"].split("/", 1)) in references
                for target in resource.get("target", [])
            ):
                references.add((rtype, rid))
                for agent in resource.get("agent", []):
                    include_reference(agent.get("who", {}).get("reference"))
        return {
            "resourceType": "Bundle",
            "type": "searchset",
            "entry": [{"resource": deepcopy(self.resources[key])} for key in sorted(references)],
        }

    def get_assessment(self, case_id: str) -> QualityAssessment:
        return assessment_from_bundle(self.history(case_id))

    def list_assessments(self) -> list[QualityAssessment]:
        case_ids = sorted(
            {
                resource["identifier"]["value"]
                for (resource_type, _), resource in self.resources.items()
                if resource_type == "Composition"
                and (resource.get("identifier") or {}).get("system") == CASE_SYSTEM
                and resource["identifier"].get("value")
            }
        )
        return [self.get_assessment(case_id) for case_id in case_ids]

    def get_case_context(self, case_id: str) -> dict[str, Any]:
        patient_ref = f"Patient/{case_id}"
        entries: list[dict[str, Any]] = []
        for (rtype, rid), resource in sorted(self.resources.items()):
            if (rtype == "Patient" and rid == case_id) or (
                rtype in ("Encounter", "Procedure", "DocumentReference")
                and (resource.get("subject") or {}).get("reference") == patient_ref
            ):
                entries.append({"resource": deepcopy(resource)})
        return case_context_from_bundle(
            case_id, {"resourceType": "Bundle", "type": "searchset", "entry": entries}
        )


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

    def list_assessments(self) -> list[QualityAssessment]:
        return [self.get_assessment(case_id) for case_id in self.gateway.list_case_ids()]

    def get_case_context(self, case_id: str) -> dict[str, Any]:
        try:
            bundle = self.gateway.case_context(case_id)
        except LookupError as error:
            raise CaseContextNotFound("Case context not found.") from error
        return case_context_from_bundle(case_id, bundle)


__all__ = [
    "AssessmentCorrupt",
    "AssessmentNotFound",
    "AssessmentRepository",
    "CaseContextNotFound",
    "InMemoryFhirRepository",
    "IrisFhirRepository",
    "assessment_from_bundle",
    "case_context_from_bundle",
]
