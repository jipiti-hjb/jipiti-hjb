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
- **AI status:** a deterministic local reference extractor and rule engine are runnable. An optional
  OpenAI-compatible AI second read can mark grounded findings and compare models, but never changes
  the deterministic grade. No claim of trained model performance or clinical validity is made.
  Without a real calibration artifact, assessment requires clinician review instead of
  automatic signing.
- **Zero egress by default:** the core makes only explicitly configured IRIS FHIR HTTP calls. The
  optional local E5 embedder uses `local_files_only=True`. If an operator explicitly configures
  `JIPITI_AI_BASE_URL`, only that AI endpoint receives synthetic document text.

See `GLOSSARY.md`, `docs/adr/`, `docs/IMPLEMENTATION_STATUS.md`, the
[frontend/Docker handoff](docs/FRONTEND_DEMO.md), and the
[AI second-read guide](docs/AI_REVIEW.md).

## Local Docker: IRIS FHIR + API + automatic XML ingestion

Requires Docker with Compose support. Configure the local IRIS credential once, then start the
complete stack including the idempotent ingestion job:

```bash
cp .env.example .env
# Edit .env locally: set JIPITI_IRIS_PASSWORD for the IRIS SuperUser account.
# The unmodified demo image uses its documented initial local credential.
docker compose --profile ingest up --build -d
```

Do not commit `.env` or real credentials. This is a **demo/developer setup**, not a production
hardened deployment. Ports intentionally avoid the original hackjakbrno Docker stack:

| Service | URL |
| --- | --- |
| Backend and interactive docs | http://localhost:8060/docs |
| Health | http://localhost:8060/health |
| Clinical review frontend | http://localhost:5173 |
| IRIS FHIR R4 | http://localhost:52774/fhir/r4 |
| IRIS Management Portal | http://localhost:52774/csp/sys/UtilHome.csp |
| IRIS SuperServer | localhost:1973 |

Synthetic `data/cases/SYN-DEMO.xml` is ingested automatically on first startup. Add more NIS
`*_documents_content.xml` or `SYN-*.xml` files to `data/cases/`; they remain read-only inside the
ingestion container. To process newly added files, run:

```bash
docker compose --profile ingest up ingest --no-deps
```

The job skips an already persisted case by default, preserving clinician-owned work across
restarts. Invalid files are reported individually and a record failure makes the job exit
non-zero. Existing drafts are recomputed only when explicitly requested with `--force`. IRIS contents live in a dedicated
named volume, so `docker compose down` does not delete them.

For API + IRIS without ingestion, omit the profile: `docker compose up --build -d`.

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

No separate frontend setup is required for Docker: `docker compose up --build -d` starts the React
review app at http://localhost:5173 and proxies API requests to the backend. For standalone frontend
development see `docs/FRONTEND_DEMO.md`.

## Backend contracts

### Create a preliminary assessment

```http
POST /api/v1/cases/assess
Content-Type: application/xml
X-Case-ID: SYN-DEMO

<PatientDocuments>...</PatientDocuments>
```

The XML adapter follows the prior project's robust `PatientDocuments`/`Operation`/`Document`
approach. `X-Case-ID` is an optional explicit pseudonymous case identifier (FHIR-safe characters,
maximum 64); it is required when the XML itself has no `SYN-XXXX` marker. The ingestion service
sends it from the source filename and verifies that the API returns the same identity. The response is a `QualityAssessment`: preliminary status, overall grade and candidate
set, CCI, Czech triage explanation, evidence spans, and individual complication events.
The transaction stores source `Patient`, `Encounter`, `Procedure`, `DocumentReference`, plus
`Composition`, metric `Observation`, grade ≥ I `AdverseEvent`, and AI `Provenance` resources.

Source evidence uses the `urn:jipiti:evidence-document` extension on `AdverseEvent`, with the
real `DocumentReference`, verbatim text, and original character offsets. FHIR R4 restricts
`AdverseEvent.suspectEntity.instance` to other resource types, so that field is not abused to
model source documents. This has also been submitted to and accepted by the local IRIS FHIR R4
endpoint during development.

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

## AI second read and model comparison

An optional OpenAI-compatible AI layer marks verbatim complication findings and compares up to four
models against the deterministic rule-engine baseline. It is non-authoritative: it does not change
the Clavien-Dindo grade, CCI, FHIR resources, or sign-off. Ungrounded or hallucinated quotes are
discarded. The API token stays server-side.

```http
GET /api/v1/ai/config
POST /api/v1/cases/{case_id}/ai-review

{"models": ["model-a", "model-b"], "include_baseline": true}
```

Configure it in `.env`:

```dotenv
JIPITI_AI_BASE_URL=https://api.openai.com/v1
JIPITI_AI_API_KEY=your-token
JIPITI_AI_MODELS=model-a,model-b
```

Any compatible provider can be used. See `docs/AI_REVIEW.md` for provider examples, grounding
rules, response fields, and safety boundaries.

## IRIS vector similarity

The backend lazily loads the offline 384-dimensional `intfloat/multilingual-e5-small` model and
indexes each ingested case automatically. IRIS stores the derived index in
`Jipiti.VectorCache` with a cosine HNSW index (`M=16`, `efConstruction=200`). FHIR remains the
canonical source of truth; the cache can be rebuilt from FHIR at any time.

```http
GET /api/v1/cases/{case_id}/similar?k=5
```

The Compose ingestion job automatically ingests `data/cases/*.xml` and then backfills vectors
from canonical FHIR documents:

```bash
docker compose --profile ingest up ingest --no-deps
```

For an existing stack, the same operation runs standalone inside the backend image:

```bash
docker compose --profile ingest run --rm ingest \
  python scripts/backfill_vectors.py --fhir-url http://iris-fhir:52773/fhir/r4
```

The vector cache deliberately stores only the vector, case identifier, grade, CCI, a SHA-256
digest, and timestamp—not a second copy of clinical documents. `GET /health` reports whether the
cache is enabled and how many cases are indexed. There is no cloud embedding provider: the model
is cached into the backend image at build time and inference is forced offline at runtime.
