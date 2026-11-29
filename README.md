# jipiti-hjb

FHIR-native backend for retrospective surgical quality assessment from Czech NIS XML. A
two-stage pipeline extracts typed findings, assembles complication events, and classifies each
event's Clavien–Dindo grade with its reasoning; the API keeps an immutable AI-to-clinician audit
trail.

## Boundaries

- **Source of truth:** IRIS FHIR R4 over HTTP. No custom `Clinical.*` SQL shadow tables.
- **Security status:** demo practitioner references only, not authentication. This API is not
  ready for patient data, external exposure, or a hospital pilot without the security follow-up
  in `docs/IMPLEMENTATION_STATUS.md`.
- **AI status:** the pipeline is two-stage. Stage 1 extracts `deviation`/`intervention`/`context`
  findings with verbatim citations; `assemble_events` groups them into complication events
  deterministically; Stage 2 classifies each event's Clavien-Dindo grade independently with the
  full evidence chain. The overall case grade is the maximum across events and CCI combines
  per-event grades. The model is disabled unless `JIPITI_AGENT_BASE` and `JIPITI_AGENT_KEY` are
  set; without it the API fails closed with `503`. No claim of trained model performance or
  clinical validity is made. Without a real calibration artifact, assessment requires clinician
  review. Document text is untrusted input; prompt injection can steer the output, so clinician
  review is mandatory.
- **Egress:** the core makes only explicitly configured IRIS FHIR HTTP calls. The primary
  decision model sends clinical text to `JIPITI_AGENT_BASE`. The local E5 embedder uses
  `local_files_only=True`.

See `GLOSSARY.md`, `docs/adr/`, and `docs/IMPLEMENTATION_STATUS.md`.

## Review UI

`frontend/` is the clinician worklist and case reader. It is a demo shell, not an
authentication boundary.

- `Moje případy` lists the latest assessment per case. Search and status filter the worklist;
  clicking a column header sorts it, and clicking a row opens the case.
- The case page renders the hospitalization as one clinical document. Each event's
  verbatim evidence is an inline highlight; clicking it opens the event panel with the
  AI's rationale, candidate grades, citations, and a clinician decision.
- The right rail groups findings into complication events. An event is open when its
  grade is unresolved, its candidate set has more than one grade, or it lists missing
  information. Open events must be confirmed, dismissed, or marked `needs_information`
  before sign-off. Context findings never create an event. Each event can be viewed as a
  causal graph, with findings nested under the findings they reference, or as a flat table.
- The bottom bar shows the case-level grade (the maximum across events), CCI, review
  progress, the next open event, and the sign-off action. A final assessment can be
  amended through the same dialog. Clinician event decisions are persisted with the
  final Composition; the original AI draft is not modified.

```bash
cd frontend
npm ci
npm run dev
# http://127.0.0.1:5174/
```

The dev server proxies `/api` and `/health` to `VITE_API_PROXY_TARGET` (default
`http://127.0.0.1:8060`). Production builds are static and nginx proxies to `backend:8050`.
The UI uses the gov.cz design system tokens and accessible controls with a small local
clinical layer; it does not load external fonts or assets.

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
| Clinician review UI | http://localhost:5173 |
| Backend and interactive docs | http://localhost:8060/docs |
| Health | http://localhost:8060/health |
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
export JIPITI_AGENT_MODEL=Qwen/Qwen3-32B
export JIPITI_AGENT_OUTPUT=native      # prompted for an API that rejects response_format
python -m jipiti.api
```

The decision-model variables are required for `POST /api/v1/cases/assess`. Without them the
endpoint returns `503` rather than inventing a grade.

## Get it running end to end

Two or three processes: this API, an OpenAI-compatible endpoint for the decision model, and
optionally a `/v1/systemone` endpoint for the decision head.

### 1. Install

```bash
uv sync --extra test          # includes pydantic-ai-slim[openai]
```

`pip install -e .` without the extra leaves the decision model unimportable, and the API answers
`503` with an install hint rather than grading.

### 2. Serve the decision model (required)

Any OpenAI-compatible `/v1/chat/completions` endpoint. On premise is the ADR-0008 default:

```bash
pip install vllm
vllm serve Qwen/Qwen3-32B --served-model-name Qwen/Qwen3-32B --max-model-len 40000
# OpenAI API on http://127.0.0.1:8000/v1
```

`--max-model-len` must cover a whole case: `decision.py` caps *output* at `max_tokens=32768`, and
a long stay plus its findings can exceed Qwen3's native 32k context.

For a hosted gateway, list the ids it actually serves before trusting a model name:

```bash
curl -s "$JIPITI_AGENT_BASE/models" -H "Authorization: Bearer $JIPITI_AGENT_KEY"
```

### 3. Serve the decision head (optional, ADR-0009)

Without one, the pipeline is exactly the LLM plus the deterministic floor.

**Laya** — CPU, 322M, calibrated probabilities and a conformal candidate set:

```bash
pip install laya
python scripts/serve_laya.py          # http://127.0.0.1:8100/v1/systemone
```

**Jev** (`autotrust/GEV-26B-Decide`) — served by Transformers, not vLLM: the model repository
ships a vLLM patch, so an unpatched `vllm serve` will not load it.

```bash
pip install "transformers[serving]"
transformers serve                    # http://localhost:8000/v1/systemone
```

26B in BF16 is roughly 52 GB of weights, so one 80 GB-class GPU. The model card tags it `en`:
usable for checking the wiring, not a valid grader for Czech clinical text.

### 4. Environment

```bash
export JIPITI_AGENT_BASE=http://127.0.0.1:8000/v1
export JIPITI_AGENT_KEY=...
export JIPITI_AGENT_MODEL=Qwen/Qwen3-32B
export JIPITI_AGENT_OUTPUT=native      # prompted for an API that rejects response_format

export JIPITI_DECISION_BASE=http://127.0.0.1:8100
export JIPITI_DECISION_MODEL=convaiinnovations/laya-multilingual
export JIPITI_DECISION_KEY=            # required by an authenticated head such as TypeSafe

export JIPITI_FHIR_URL=...        # omit to use the in-memory repository
python -m jipiti.api              # http://127.0.0.1:8050/docs
```

Plain `http` is accepted for loopback only. A head on another host needs TLS, or
`JIPITI_DECISION_ALLOW_HTTP=1`, which is an explicit statement that that network is trusted.

Keep `.env` LF-only: a CRLF file leaks `\r` into every value, and a model id with a trailing
carriage return is a provider 404 that reads like a wrong model name.

### 5. Confirm the wiring before assessing anything

```bash
curl -s http://127.0.0.1:8050/health
```

`decision_model` must be the served id, `decision_model_prompt` a 16-hex fingerprint,
`decision_head` the head id or `null`, and `calibration` stays `not-configured`.
`"decision_model": "not-configured"` means the two agent variables are missing, and the
assessment then answers `503`. A configured head that cannot be reached fails closed with `502`
on the first assessment, and `/health` still lists it.

### 6. One case, end to end

```bash
curl -s -X POST http://127.0.0.1:8050/api/v1/cases/assess \
  -H "Content-Type: application/xml" -H "X-Case-ID: SYN-DEMO" \
  --data-binary @data/cases/SYN-DEMO.xml

curl -s -X POST http://127.0.0.1:8050/api/v1/cases/SYN-DEMO/sign-off \
  -H "Content-Type: application/json" \
  -d '{"action":"select","practitioner":"Practitioner/surgeon","grade":"IIIb"}'
```

An event with more than one candidate, no grade, or missing information is open for review, and
sign-off then needs a decision for it in `event_reviews` (`{"event_id": "E1", "decision":
"confirmed"}`), otherwise it answers `422`. Ask `GET /api/v1/cases/{case_id}` first and check the
event's `candidate_grades` width.

### 7. Measure, do not assume

```bash
python scripts/evaluate_cases.py  --split BLIND
python scripts/evaluate_events.py --split BLIND     # needs data/event_labels.jsonl
```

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
typed findings, `why`, `missing_information`, and a Czech explanation. It also carries `events`,
one entry per complication event with `event_id`, `finding_ids`, and that event's own
`Assessment`; each event's verdict is persisted as a `complication-event` Observation linked to
the finding resources, while clinician-owned versions carry only the case-level grade.

Each finding is one of three kinds: `deviation`, `intervention`, or `context`. Content is
freetext. `target_finding_ids` links a finding to earlier findings, so a cascade is an explicit
DAG. The transaction stores source `Patient`, `Encounter`, `Procedure`, `DocumentReference`, plus
`Composition`, metric and complication-event `Observation`, and AI/clinician `Provenance` resources.
A `deviation` maps to `AdverseEvent`, an `intervention` to `Procedure`, and a `context` finding to
`Observation`.
Finding links use `urn:jipiti:target-finding`; source evidence uses
`urn:jipiti:evidence-document` with the real `DocumentReference`, verbatim text, and original
character offsets. FHIR R4 restricts `AdverseEvent.suspectEntity.instance` to other resource
types, so that field is not abused to model source documents. If a citation still cannot be
resolved after the model retries, the finding is kept and `ungrounded_evidence` is `true`.

### Read current assessment, worklist, or immutable history

```http
GET /api/v1/cases
GET /api/v1/cases/{case_id}
GET /api/v1/cases/{case_id}/history
```

The current representation is reconstructed from FHIR resources. The worklist returns summary
fields only (`case_id`, status, grade, candidate set, CCI, open review count, and flags) for the
latest version of each case. The history is a FHIR search bundle with composition versions,
included metrics/findings, and provenance records.

### Clinician sign-off

```http
POST /api/v1/cases/{case_id}/sign-off
Content-Type: application/json

{
  "action": "select",
  "practitioner": "Practitioner/surgeon",
  "grade": "IIIa",
  "comment_cs": "Drenáž v lokální anestézii.",
  "event_reviews": [
    {"event_id": "E1", "decision": "confirmed", "grade": "IIIb", "comment": ""},
    {"event_id": "E2", "decision": "dismissed", "comment": "Pooperační výživa, nikoli komplikace."}
  ]
}
```

Actions are `select`, `correct`, and `amend`.

- `select` requires a grade from the overall candidate set, including a singleton unresolved
  candidate.
- `correct` manually resolves Red or changes the grade, requiring `grade`.
- `amend` revises an already clinician-owned assessment and also requires `grade`.
- Every open event requires a review. A `confirmed` review may carry an optional `grade`
  override; `dismissed` and `needs_information` reviews require a comment. Reviews are stamped
  with the practitioner and time and stored as `urn:jipiti:event-review` extensions on the final
  Composition; the AI draft stays immutable.

Each action creates a new version, links `Composition.relatesTo: replaces`, retains the original
AI draft reference, and adds a clinician `Provenance` record. It never mutates the original
preliminary Composition or deletes the source adjudication trail. Sign-off clears the draft's
missing-information list and requires a comment when evidence is ungrounded.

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

## Automatic clinician feedback RAG loop

When IRIS vector search is enabled (`JIPITI_VECTOR_ENABLED=1`, and `JIPITI_RAG_ENABLED` is not
explicitly set to `0`), the backend maintains a second derived, rebuildable IRIS HNSW table
(`Jipiti.FeedbackRagCache`, `FeedbackRagHNSWIdx`, cosine distance, `M=16`, `efConstruction=200`)
for clinician-verified precedents:

- **Indexing on sign-off:** every `POST /api/v1/cases/{case_id}/sign-off` (both approvals and
  disagreements/overrides) stays canonical in FHIR R4 and is automatically indexed into
  `Jipiti.FeedbackRagCache` without blocking sign-off on vector store failures.
- **Stage 2 retrieval:** Stage 1 finding extraction stays unchanged. Before Stage 2 classifies each
  complication event, the pipeline queries `Jipiti.FeedbackRagCache` (excluding the current
  `case_id`, zero-event `CASE` records, and `BLIND` split entries by default via
  `JIPITI_RAG_EXCLUDE_BLIND=1` and `JIPITI_SPLIT_MANIFEST`) and passes matching clinician-verified
  cases in `similar_clinician_verified_cases`. Retrieved precedents are returned on
  `QualityAssessment.rag_precedents` and summarized in `explanation_cs`.
- **Inspection & rebuild:** `GET /health` reports `feedback_rag` status and indexed count,
  `GET /api/v1/rag/feedback` lists indexed precedents, and
  `python scripts/backfill_vectors.py --include-feedback [--split-manifest ...]` rebuilds
  `Jipiti.FeedbackRagCache` from canonical `final` and `amended` FHIR `Composition` resources.
