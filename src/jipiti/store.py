"""FHIR-only repositories, including reconstruction needed by clinician sign-off."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from .fhir import CASE_SYSTEM, IrisFhirGateway, build_assessment_resources, build_case_resources
from .models import CDGrade, EvidenceSpan, Finding, FindingKind, QualityAssessment


class AssessmentNotFound(LookupError):
    """No Quality Assessment exists for the requested case."""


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

    composition = max(compositions, key=version)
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
                evidence=evidence,
                target_finding_ids=targets,
            )
        )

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
        signed_by=None if author == "Device/cdc-ai-pipeline" else author,
        original_ai_draft_id=(original or {}).get("valueReference", {}).get("reference", "").split("/")[-1]
        or None,
        replaces_assessment_id=replacement.split("/")[-1] if replacement else None,
    )


class AssessmentRepository(Protocol):
    def save_assessment(self, case: Any | None, assessment: QualityAssessment) -> None: ...
    def get_assessment(self, case_id: str) -> QualityAssessment: ...
    def history(self, case_id: str) -> dict[str, Any]: ...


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


__all__ = [
    "AssessmentCorrupt",
    "AssessmentNotFound",
    "AssessmentRepository",
    "InMemoryFhirRepository",
    "IrisFhirRepository",
    "assessment_from_bundle",
]
