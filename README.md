# jipiti-hjb

FHIR-native backend for retrospective surgical quality assessment from Czech NIS XML.
A decision model extracts typed findings and returns the Clavien–Dindo grade with its
reasoning; the API keeps an immutable AI-to-clinician audit trail and exposes typed contracts
for the included React clinical review frontend.

## Boundaries

- **Source of truth:** IRIS FHIR R4 over HTTP. No custom `Clinical.*` SQL shadow tables.
- **Security status:** demo practitioner references only, not authentication. This API is not
  ready for patient data, external exposure, or a hospital pilot without the security follow-up
  in `docs/IMPLEMENTATION_STATUS.md`.
- **AI status:** one Pydantic-AI decision model extracts `deviation`/`intervention`/`context`
  findings and returns the grade, `why`, and `missing_information`. There is no deterministic
  rule engine. The model is disabled unless `JIPITI_AGENT_BASE` and `JIPITI_AGENT_KEY` are set;
  without it the API fails closed with `503`. An optional OpenAI-compatible AI second read can
  mark grounded findings and compare models, but never changes the primary grade. No claim of
  trained model performance or clinical validity is made. Without a real calibration artifact,
  assessment requires clinician review. Document text is untrusted input; prompt injection can
  steer the output, so clinician review is mandatory.
- **Egress:** the core makes only explicitly configured IRIS FHIR HTTP calls. The primary
  decision model sends clinical text to `JIPITI_AGENT_BASE`; the optional AI second read sends
  text only to `JIPITI_AI_BASE_URL`. The local E5 embedder uses `local_files_only=True`.

See `GLOSSARY.md`, `docs/adr/`, `docs/IMPLEMENTATION_STATUS.md`, the
[frontend/Docker handoff](docs/FRONTEND_DEMO.md), and the
[AI second-read guide](docs/AI_REVIEW.md).

## Local Docker: IRIS FHIR + API + automatic XML ingestion

Requires Docker with Compose support. Configure the local IRIS credential once, then start the
complete stack including the idempotent ingestion job:

```bash
cp .env.example .env
# Edit .env locally: set JIPITI_IRIS_PASSWORD for the IRIS SuperUser account.
# Set JIPITI_AGENT_BASE and JIPITI_AGENT_KEY for the decision model; the ingest profile
# fails closed without them. The unmodified demo image uses its documented initial credential.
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

The tests use a fake decision model for the pipeline and exercise the Pydantic-AI output
validator without calling a provider. Install `.[test]` to run them; `.[agent]` is the runtime
extra for the API.

The suite also runs without pytest when runtime dependencies are available:

```bash
PYTHONPATH=src python -m unittest discover -s tests -t . -v
```

## Run the API

The default is a non-production in-memory **FHIR resource** repository. Install the decision
model extra before running the API locally:

```bash
pip install -e ".[agent]"
python -m jipiti.api
# http://127.0.0.1:8050/docs
```

To use IRIS, provide configuration through the environment, never in committed files:

```bash
export JIPITI_FHIR_URL=http://localhost:52773/fhir/r4
export JIPITI_FHIR_USER=...
export JIPITI_FHIR_PASSWORD=...
export JIPITI_AGENT_BASE=https://your-approved-provider/v1
export JIPITI_AGENT_KEY=...
export JIPITI_AGENT_MODEL=deepseek-flash
python -m jipiti.api
```

The decision-model variables are required for `POST /api/v1/cases/assess`. Without them the
endpoint returns `503` rather than inventing a grade.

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
sends it from the source filename and verifies that the API returns the same identity. The
response is a `QualityAssessment`: preliminary status, overall grade or candidate set, CCI,
typed findings, `why`, `missing_information`, and a Czech explanation.

Each finding is one of three kinds: `deviation`, `intervention`, or `context`. Content is
freetext. `target_finding_ids` links a finding to earlier findings, so a cascade is an explicit
DAG. The transaction stores source `Patient`, `Encounter`, `Procedure`, `DocumentReference`, plus
`Composition`, metric `Observation`, and AI/clinician `Provenance` resources. A `deviation` maps to
`AdverseEvent`, an `intervention` to `Procedure`, and a `context` finding to `Observation`.
Finding links use `urn:jipiti:target-finding`; source evidence uses
`urn:jipiti:evidence-document` with the real `DocumentReference`, verbatim text, and original
character offsets. FHIR R4 restricts `AdverseEvent.suspectEntity.instance` to other resource
types, so that field is not abused to model source documents. If a citation still cannot be
resolved after the model retries, the finding is kept and `ungrounded_evidence` is `true`.

### Read current assessment or immutable history

```http
GET /api/v1/cases/{case_id}
GET /api/v1/cases/{case_id}/history
```

The current representation is reconstructed from FHIR resources. The history is a FHIR search
bundle with composition versions, included metrics/findings, and provenance records.

### Clinician sign-off

```http
POST /api/v1/cases/{case_id}/sign-off
Content-Type: application/json

{
  "action": "select",
  "practitioner": "Practitioner/surgeon",
  "grade": "IIIa",
  "comment_cs": "Drenáž v lokální anestézii."
}
```

Actions are `select`, `correct`, and `amend`.

- `select` requires a grade from the overall candidate set, including a singleton unresolved
  candidate.
- `correct` manually resolves Red or changes the grade, requiring `grade`.
- `amend` revises an already clinician-owned assessment and also requires `grade`.

Each action creates a new version, links `Composition.relatesTo: replaces`, retains the original
AI draft reference, and adds a clinician `Provenance` record. It never mutates the original
preliminary Composition or deletes the source adjudication trail. Sign-off clears the draft's
missing-information list and requires a comment when evidence is ungrounded.

## AI second read and model comparison

An optional OpenAI-compatible AI layer marks verbatim complication findings and compares up to four
models against the typed-findings baseline. It is non-authoritative: it does not change the primary
Clavien-Dindo grade, CCI, FHIR resources, or sign-off. Ungrounded or hallucinated quotes are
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
