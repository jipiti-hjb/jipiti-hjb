# jipiti-hjb

FHIR-native backend for retrospective surgical quality assessment from Czech NIS XML.
The API grades postoperative complication events using Clavien–Dindo, computes CCI,
keeps an immutable AI-to-clinician audit trail, and exposes typed contracts for a separate
frontend implementation.

## Boundaries

- **Source of truth:** IRIS FHIR R4 over HTTP. No custom `Clinical.*` SQL shadow tables.
- **Security status:** demo practitioner references only, not authentication. This API is not
  ready for patient data, external exposure, or a hospital pilot without the security follow-up
  in `docs/IMPLEMENTATION_STATUS.md`.
- **AI status:** a deterministic local reference extractor and rule engine are runnable. No
  claim of DSPy prompt optimization, trained model performance, or clinical validity is made.
  Without a real calibration artifact, assessment requires clinician review instead of
  pretending to be calibrated.
- **Zero egress:** the core makes only explicitly configured IRIS FHIR HTTP calls. The optional
  local E5 embedder uses `local_files_only=True`; it never downloads models implicitly.

See `GLOSSARY.md`, `docs/adr/`, and `docs/IMPLEMENTATION_STATUS.md`.

## Test

Python 3.11+:

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate
# Unix: source .venv/bin/activate
pip install -e ".[test]"
pytest -q
```

The suite also runs without pytest when runtime dependencies are available:

```bash
PYTHONPATH=src python -m unittest discover -s tests -t . -v
```

## Run the API

The default is a non-production in-memory **FHIR resource** repository:

```bash
python -m jipiti.api
# http://127.0.0.1:8050/docs
```

To use IRIS, provide configuration through the environment, never in committed files:

```bash
export JIPITI_FHIR_URL=http://localhost:52773/fhir/r4
export JIPITI_FHIR_USER=...
export JIPITI_FHIR_PASSWORD=...
python -m jipiti.api
```

No frontend is included.

## Backend contracts

### Create a preliminary assessment

```http
POST /api/v1/cases/assess
Content-Type: application/xml

<PatientDocuments>...</PatientDocuments>
```

The XML adapter follows the prior project's robust `PatientDocuments`/`Operation`/`Document`
approach. The response is a `QualityAssessment`: preliminary status, overall grade and candidate
set, CCI, Czech triage explanation, evidence spans, and individual complication events.
The transaction stores source `Patient`, `Encounter`, `Procedure`, `DocumentReference`, plus
`Composition`, metric `Observation`, grade ≥ I `AdverseEvent`, and AI `Provenance` resources.

### Read current assessment or immutable history

```http
GET /api/v1/cases/{case_id}
GET /api/v1/cases/{case_id}/history
```

The current representation is reconstructed from FHIR resources. The history is a FHIR search
bundle with composition versions, included metrics/events, and provenance records.

### Clinician sign-off

```http
POST /api/v1/cases/{case_id}/sign-off
Content-Type: application/json

{
  "action": "select",
  "practitioner": "Practitioner/surgeon",
  "grade": "IIIa",
  "comment_cs": "Drenáž v lokální anestézii.",
  "event_grades": {}
}
```

Actions are `confirm`, `select`, `correct`, and `amend`.

- `confirm` accepts an unambiguous Green draft.
- `select` requires a grade in the candidate set; ambiguous independent events may require
  explicit `event_grades` keyed by event id.
- `correct` manually resolves Red or changes the grade, requiring `grade`.
- `amend` revises an already clinician-owned assessment and also requires `grade`.

Each action creates a new version, links `Composition.relatesTo: replaces`, retains the original
AI draft reference, and adds a clinician `Provenance` record. It never mutates the original
preliminary Composition or deletes the source adjudication trail.

## Optional local vectors

```bash
pip install -e ".[vectors]"
```

`similarity.py` supplies the strict-offline E5 adapter, validated cosine scoring, an exact
small-cohort index, and an optional derived `hnswlib` index (`M=16`, `efConstruction=200`).
Indexes are derived accelerators, not a second clinical source of truth. E5 prefixes are
`query: ` and `passage: `; vectors default to the 384-dimensional
`intfloat/multilingual-e5-small` model. No cloud embedding provider is configured.
