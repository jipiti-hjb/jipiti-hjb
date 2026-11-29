"""FHIR-only repositories, including reconstruction needed by clinician sign-off."""

from __future__ import annotations

import base64
import binascii
import re
from copy import deepcopy
from datetime import UTC, datetime
from typing import Any, Protocol

import httpx
from pydantic import ValidationError

from .fhir import ANCHOR, CASE_SYSTEM, IrisFhirGateway, build_assessment_resources, build_case_resources
from .models import (
    EVENT_FINDING_KINDS,
    Assessment,
    CDGrade,
    DecisionVerdict,
    EventAssessment,
    EventReview,
    EventReviewDecision,
    EvidenceSpan,
    Finding,
    FindingKind,
    ModelProvenance,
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


def _assessment_version(composition: dict[str, Any]) -> int:
    item = extension(composition, "urn:jipiti:assessment-version") or {}
    return item.get("valueInteger", 1)


def _composition_recency(composition: dict[str, Any]) -> tuple[int, datetime]:
    value = composition.get("date")
    parsed = datetime.min.replace(tzinfo=UTC)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            parsed = datetime.min.replace(tzinfo=UTC)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
    return (_assessment_version(composition), parsed)


def _parse_grades(value: str) -> list[CDGrade]:
    return [CDGrade(item.strip()) for item in value.split(",")]


def _first_component(components: dict[str, list[dict[str, Any]]], code: str) -> dict[str, Any] | None:
    items = components.get(code)
    return items[0] if items else None


def assessment_from_bundle(bundle: dict[str, Any]) -> QualityAssessment:
    try:
        return _assessment_from_bundle(bundle)
    except (AssessmentNotFound, AssessmentCorrupt):
        raise
    except (KeyError, IndexError, TypeError, ValidationError) as error:
        raise AssessmentCorrupt("Malformed Quality Assessment FHIR bundle.") from error


def _decision_from_components(components: dict[str, list[dict[str, Any]]]) -> DecisionVerdict | None:
    """Rebuild a typed-decision verdict from its event Observation components."""
    model_component = _first_component(components, "decision-model-id")
    if model_component is None:
        return None
    model_id = model_component.get("valueString") or ""
    if not model_id:
        return None
    choice_component = _first_component(components, "decision-choice")
    candidates_component = _first_component(components, "decision-candidate-set")
    confidence_component = _first_component(components, "decision-confidence")
    probabilities: dict[str, float] = {}
    for component in components.get("decision-probability", []):
        try:
            grade = next(
                item["valueCode"]
                for item in component.get("extension", [])
                if item.get("url") == "urn:jipiti:decision-grade"
            )
            probabilities[str(grade)] = float(component["valueQuantity"]["value"])
        except (KeyError, IndexError, StopIteration, TypeError, ValueError):
            continue
    try:
        choice = (
            CDGrade(choice_component["valueCodeableConcept"]["coding"][0]["code"])
            if choice_component
            else None
        )
    except (KeyError, IndexError, TypeError, ValueError):
        choice = None
    return DecisionVerdict(
        model_id=model_id,
        choice=choice,
        candidates=_parse_grades(candidates_component.get("valueString", "")) if candidates_component else [],
        confidence=float(confidence_component["valueQuantity"]["value"]) if confidence_component else 0.0,
        probabilities=probabilities,
    )


def _assessment_from_bundle(bundle: dict[str, Any]) -> QualityAssessment:
    resources = [entry["resource"] for entry in bundle.get("entry", []) if "resource" in entry]
    compositions = [
        r
        for r in resources
        if r.get("resourceType") == "Composition" and r.get("identifier", {}).get("system") == CASE_SYSTEM
    ]
    if not compositions:
        raise AssessmentNotFound("Quality Assessment not found.")

    composition = max(compositions, key=_composition_recency)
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
        candidates = tuple(_parse_grades(candidate_observation["valueString"]))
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

    reviews: list[EventReview] = []
    for item in composition.get("extension", []):
        if item.get("url") != "urn:jipiti:event-review":
            continue
        fields = {nested["url"]: nested for nested in item.get("extension", [])}
        event_id = fields.get("event-id", {}).get("valueString")
        decision_value = fields.get("decision", {}).get("valueString")
        grade_value = fields.get("grade", {}).get("valueString")
        practitioner = fields.get("practitioner", {}).get("valueString")
        reviewed_at_value = fields.get("reviewed-at", {}).get("valueDateTime")
        if not event_id or not decision_value or not practitioner or not reviewed_at_value:
            raise AssessmentCorrupt("Clinician event review extension is incomplete.")
        try:
            reviews.append(
                EventReview(
                    event_id=event_id,
                    decision=EventReviewDecision(decision_value),
                    grade=CDGrade(grade_value) if grade_value else None,
                    comment=fields.get("comment", {}).get("valueString", ""),
                    practitioner=practitioner,
                    reviewed_at=datetime.fromisoformat(reviewed_at_value),
                )
            )
        except (ValueError, ValidationError) as error:
            raise AssessmentCorrupt("Clinician event review extension is invalid.") from error

    event_refs = [
        entry["reference"]
        for section in composition.get("section", [])
        if section.get("title") == "Events"
        for entry in section.get("entry", [])
    ]
    if (
        composition["status"] == "preliminary"
        and not event_refs
        and any(finding.kind in EVENT_FINDING_KINDS for finding in findings)
    ):
        raise AssessmentCorrupt(
            "Preliminary assessment has findings but no persisted event assessments; re-assess the case."
        )
    events: list[EventAssessment] = []
    for reference in event_refs:
        resource = resource_by_ref.get(reference)
        if resource is None:
            raise AssessmentCorrupt(f"FHIR bundle is missing event resource {reference}.")
        event_id = extension_value(resource, "urn:jipiti:event-id")
        if not event_id:
            raise AssessmentCorrupt(f"Event {reference} lacks its event id extension.")
        finding_ids: list[str] = []
        for item in resource.get("extension", []):
            if item.get("url") != "urn:jipiti:event-finding":
                continue
            finding_reference = item.get("valueReference", {}).get("reference", "")
            if finding_reference not in finding_id_by_ref:
                raise AssessmentCorrupt(f"Event {event_id} references unknown finding {finding_reference}.")
            finding_ids.append(finding_id_by_ref[finding_reference])
        components: dict[str, list[dict[str, Any]]] = {}
        for component in resource.get("component", []):
            code = component.get("code", {}).get("coding", [{}])[0].get("code")
            components.setdefault(code, []).append(component)
        grade_component = _first_component(components, "clavien-dindo-grade")
        if grade_component is not None:
            event_grade = CDGrade(grade_component["valueCodeableConcept"]["coding"][0]["code"])
        else:
            event_grade = None
        candidate_component = _first_component(components, "grade-candidate-set")
        if candidate_component is not None:
            candidate_grades = _parse_grades(candidate_component["valueString"])
        else:
            candidate_grades = [event_grade] if event_grade is not None else []
        why_component = _first_component(components, "event-why")
        event_why = why_component.get("valueString") if why_component else None
        if not event_why:
            raise AssessmentCorrupt(f"Event {event_id} lacks its reasoning.")
        event_missing = [item["valueString"] for item in components.get("missing-information", [])]
        decision_verdict = _decision_from_components(components)
        try:
            events.append(
                EventAssessment(
                    event_id=event_id,
                    finding_ids=finding_ids,
                    assessment=Assessment(
                        grade=event_grade,
                        candidate_grades=candidate_grades,
                        why=event_why,
                        missing_information=event_missing,
                        decision=decision_verdict,
                    ),
                )
            )
        except ValidationError as error:
            raise AssessmentCorrupt(f"Event {event_id} has an invalid assessment.") from error

    author = (composition.get("author") or [{}])[0].get("reference")
    original = extension(composition, "urn:jipiti:original-ai-draft")
    replacement = (composition.get("relatesTo") or [{}])[0].get("targetReference", {}).get("reference")
    traffic_light_value = value_code("traffic-light")
    if traffic_light_value not in ("Green", "Yellow", "Red"):
        raise AssessmentCorrupt("FHIR bundle has no valid traffic-light observation.")
    model_id = extension_value(composition, "urn:jipiti:model-id")
    prompt_fingerprint = extension_value(composition, "urn:jipiti:prompt-fingerprint")
    model_provenance = (
        ModelProvenance(
            model_id=model_id,
            decision_model_id=extension_value(composition, "urn:jipiti:decision-model-id") or "",
            structured_output=extension_value(composition, "urn:jipiti:structured-output") or "",
            prompt_fingerprint=prompt_fingerprint,
            endpoint=extension_value(composition, "urn:jipiti:model-endpoint") or "",
            provider=extension_value(composition, "urn:jipiti:model-provider") or "unknown",
        )
        if model_id and prompt_fingerprint
        else None
    )
    return QualityAssessment(
        assessment_id=composition["id"],
        case_id=composition["identifier"]["value"],
        version=_assessment_version(composition),
        status=composition["status"],
        traffic_light=traffic_light_value,
        explanation_cs=(first("clinician-explanation-cs") or {}).get(
            "valueString", "Vysvětlení není uloženo"
        ),
        grade=grade,
        candidate_set=candidates,
        cci=cci_value,
        findings=findings,
        events=events,
        why=(first("assessment-why") or {}).get("valueString", ""),
        missing_information=missing,
        structural_check=None,
        provenance=model_provenance,
        event_reviews=reviews,
        signed_by=None if author == "Device/cdc-ai-pipeline" else author,
        original_ai_draft_id=(original or {}).get("valueReference", {}).get("reference", "").split("/")[-1]
        or None,
        replaces_assessment_id=replacement.split("/")[-1] if replacement else None,
    )


def original_draft_from_bundle(
    history_bundle: dict[str, Any],
    original_draft_id: str | None = None,
) -> QualityAssessment | None:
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
            target_comp = max(prelims, key=_composition_recency)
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
    def create_assessment(self, case: Any, assessment: QualityAssessment) -> None: ...
    def save_revision(self, assessment: QualityAssessment) -> None: ...
    def get_assessment(self, case_id: str) -> QualityAssessment: ...
    def list_assessments(self) -> list[QualityAssessment]: ...
    def history(self, case_id: str) -> dict[str, Any]: ...
    def get_case_context(self, case_id: str) -> dict[str, Any]: ...


class InMemoryFhirRepository:
    """Test/development repository whose canonical state is FHIR resources, not a second model."""

    def __init__(self):
        self.resources: dict[tuple[str, str], dict[str, Any]] = {}

    def create_assessment(self, case: Any, assessment: QualityAssessment) -> None:
        self._save(build_case_resources(case) + build_assessment_resources(assessment))

    def save_revision(self, assessment: QualityAssessment) -> None:
        self._save(build_assessment_resources(assessment))

    def _save(self, resources: list[dict[str, Any]]) -> None:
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

    def create_assessment(self, case: Any, assessment: QualityAssessment) -> None:
        self.gateway.save(build_case_resources(case) + build_assessment_resources(assessment))

    def save_revision(self, assessment: QualityAssessment) -> None:
        self.gateway.save(build_assessment_resources(assessment))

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
    "original_draft_from_bundle",
]
