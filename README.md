# Komplikace mezi řádky (jipiti-hjb)

[![test](https://github.com/jipiti-hjb/jipiti-hjb/actions/workflows/test.yml/badge.svg)](https://github.com/jipiti-hjb/jipiti-hjb/actions/workflows/test.yml)

Retrospective surgical quality assessment from Czech NIS XML. Every grade points to a verbatim
quote, a typed finding, an assembled complication event, and a clinician's signed decision in
FHIR.

Hackathon prototype. Synthetic data only. Not a medical device. No clinical validation claimed.

## How it works

1. The XML adapter turns NIS `PatientDocuments` into FHIR source resources.
2. Stage 1 extracts `deviation`, `intervention`, and `context` findings with verbatim citations.
3. `assemble_events` groups linked findings into complication events.
4. Stage 2 grades each event independently, with that event's evidence chain. An optional
   `/v1/systemone` decision head may return probabilities; it only widens the candidate set and
   never replaces the LLM's grade.
5. A clinician reviews open events and signs off. FHIR keeps the AI draft, the clinician's
   provenance, and the model provenance.
6. When IRIS vectors are enabled, each sign-off becomes a clinician-verified precedent for later
   Stage 2 retrieval.

The overall grade is the maximum across events. CCI uses Slankamenac arithmetic over the event
grades. Every citation is checked against the source text; if a quote cannot be resolved after
the retries, the finding is kept and flagged `ungrounded_evidence`. A grade the model cannot
support becomes a candidate set with missing information.

The decision model and the optional decision head sit behind separate protocols. You can replace
either one without touching FHIR, the review UI, or sign-off. No custom model training is
required.

## Status and limits

- No authentication. The API accepts demo practitioner references.
- No de-identification. Clinical text goes to the configured model endpoint.
- No calibration artifact. Drafts stay Yellow or Red; a clinician must review them.
- Prompt injection can steer the output. Clinician review is the only guard.
- There is no live IRIS test in CI. FHIR bundles are validated with `fhir.resources`; repository
  HTTP behavior is mocked.
- RAG retrieval is derived from clinician sign-offs and excludes the BLIND split by default. It
  is not a calibrated model and does not replace review.
- The deterministic structural check scores 91.5% exact on the synthetic BLIND split (n=200).
  The full two-stage pipeline's latest internal runs are around 90% case-level agreement, but
  that result is unpublished and not reproducible from this repository without a provider run.
  Treat both as internal regression signals, not clinical validation.

The detailed list of what is and is not built is in `docs/IMPLEMENTATION_STATUS.md`.

## See it without an API key

`JIPITI_DEMO_MODE=1` seeds the synthetic `SYN-DEMO` case with a fixed fixture model. Set
`JIPITI_DEMO_CACHED=1` to also load the captured assessments in `data/demo`, including the
multi-event `SYN-9904` case. The actual service, FHIR mapping, review UI, and sign-off run;
no provider, IRIS, vectors, or RAG are used. The default stays fail-closed.

```bash
docker compose -f docker-compose.demo.yml up --build
# http://127.0.0.1:5175/
```

Local:

```bash
uv sync --extra test
JIPITI_DEMO_MODE=1 JIPITI_DEMO_CACHED=1 JIPITI_PORT=8061 uv run python -m jipiti.api
cd frontend
npm ci
VITE_API_PROXY_TARGET=http://127.0.0.1:8061 npm run dev
# http://127.0.0.1:5174/
```

The captured files and their limits are described in `data/demo/README.md`.

## Review UI

`frontend/` is the clinician worklist and case reader. It is a demo shell, not an authentication
boundary.

The worklist shows the latest assessment per case. The case page shows the hospitalization as one
document, with event evidence highlighted inline and a right rail for findings and events. Context
findings never create an event. Open events must be confirmed, dismissed, or marked
`needs_information` before sign-off. The bottom bar shows the case grade, CCI, review progress,
and the sign-off action.

The dev server proxies `/api` and `/health` to `VITE_API_PROXY_TARGET` (default
`http://127.0.0.1:8060`). Production builds are static and nginx proxies to `backend:8050`. The UI
uses gov.cz design system tokens and accessible controls.

## Run the full stack

Requires Docker with Compose support. Copy `.env.example` to `.env`, set the IRIS password, and
set the model endpoint and key. The ingest profile fails closed without them.

```bash
cp .env.example .env
# Edit .env locally: set JIPITI_IRIS_PASSWORD for the IRIS SuperUser account.
# Set JIPITI_AGENT_BASE and JIPITI_AGENT_KEY for the decision model.
docker compose --profile ingest up --build -d
```

| Service | URL |
| --- | --- |
| Clinician review UI | http://localhost:5173 |
| Backend and interactive docs | http://localhost:8060/docs |
| Health | http://localhost:8060/health |
| IRIS FHIR R4 | http://localhost:52774/fhir/r4 |

`data/cases/SYN-DEMO.xml` is ingested on first startup. Add more NIS XML files to
`data/cases/`; the job skips cases that already exist and preserves clinician work. Run it again
with:

```bash
docker compose --profile ingest up ingest --no-deps
```

To load a ten-case sample set instead of the full corpus, see `data/samples/README.md`.

For API and IRIS without ingestion, use `docker compose up --build -d`. This is a
demo/developer setup, not a hardened deployment. Do not commit `.env` or real credentials.

## Run locally with a model

Any OpenAI-compatible `/v1/chat/completions` endpoint works. The ADR-0008 default is on-premise
Qwen:

```bash
pip install vllm
vllm serve Qwen/Qwen3-32B --served-model-name Qwen/Qwen3-32B --max-model-len 40000
# http://127.0.0.1:8000/v1
```

Set the environment, then start the API:

```bash
export JIPITI_AGENT_BASE=http://127.0.0.1:8000/v1
export JIPITI_AGENT_KEY=local
export JIPITI_AGENT_MODEL=Qwen/Qwen3-32B
export JIPITI_AGENT_OUTPUT=native
uv run python -m jipiti.api
```

`JIPITI_AGENT_OUTPUT=native` sends a JSON schema. Use `prompted` for endpoints that reject
`response_format` or forced tool choice. The choice is recorded in `ModelProvenance`.

An optional decision head serves `/v1/systemone` and returns probabilities:

```bash
pip install laya
python scripts/serve_laya.py
# http://127.0.0.1:8100/v1/systemone

export JIPITI_DECISION_BASE=http://127.0.0.1:8100
export JIPITI_DECISION_MODEL=convaiinnovations/laya-multilingual
```

A head on a non-loopback host needs TLS. `JIPITI_DECISION_ALLOW_HTTP=1` is an explicit opt-out for
a trusted network. Check the wiring before assessing:

```bash
curl -s http://127.0.0.1:8050/health
```

`decision_model` must be the served id, `decision_model_prompt` a fingerprint, `decision_head` the
head id or `null`, and `structured_output` the selected mode. `"decision_model": "not-configured"`
means the agent variables are missing, and assessment returns `503`.

## Test

```bash
uv sync --extra test
uv run pytest -q
```

The Python tests use a fake decision model and never call a provider. The frontend:

```bash
cd frontend
npm ci
npm test
npm run build
```

## API

`POST /api/v1/cases/assess` accepts `application/xml` and an optional `X-Case-ID` header. It
returns a `QualityAssessment` with preliminary status, grade or candidate set, CCI, findings,
events, `why`, `missing_information`, model provenance, and a Czech explanation. The endpoint
returns `503` when no model is configured.

`GET /api/v1/cases` returns worklist summaries. `GET /api/v1/cases/{case_id}` returns the current
assessment. `GET /api/v1/cases/{case_id}/history` returns the FHIR history bundle.
`GET /api/v1/cases/{case_id}/similar?k=5` returns similar cases. `GET /api/v1/rag/feedback` lists
indexed clinician precedents. `POST /api/v1/cases/{case_id}/sign-off` records a clinician decision.

```json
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

Actions are `select`, `correct`, and `amend`. Each action creates a new FHIR version, keeps the
original AI draft, and adds a clinician `Provenance` record. Every open event needs a review.
`dismissed` and `needs_information` need a comment. A `confirmed` review may carry a per-event
grade override for audit; it does not feed CCI or replace the case grade.

`GET /health` reports the repository, model and head ids, prompt fingerprint, structured-output
mode, vector cache, and feedback RAG status. See `/docs` for the full schema.

## FHIR, vectors, and RAG

IRIS FHIR R4 is the source of truth. A deviation maps to `AdverseEvent`, an intervention to
`Procedure`, and a context finding to `Observation`. Evidence links use
`urn:jipiti:evidence-document`; finding links use `urn:jipiti:target-finding`. ADR-0001 and
ADR-0006 describe the FHIR model and the immutable draft. Model and head ids, the prompt
fingerprint, endpoint origin, and structured-output mode are stored as `ModelProvenance`.

The backend loads the local 384-dimensional `intfloat/multilingual-e5-small` model and indexes
each case in IRIS with a cosine HNSW index. The cache is derived from FHIR and can be rebuilt. It
stores the vector, case identifier, grade, CCI, a SHA-256 digest, and a timestamp, not a second
copy of clinical documents. No clinical text leaves the machine for embeddings.

When `JIPITI_VECTOR_ENABLED=1` and RAG is not explicitly disabled, sign-off also indexes a
clinician-verified precedent in `Jipiti.FeedbackRagCache`. Stage 2 retrieves matching precedents,
excluding the current case and the BLIND split by default (`JIPITI_RAG_EXCLUDE_BLIND=1`,
`JIPITI_SPLIT_MANIFEST`). Precedents appear on `QualityAssessment.rag_precedents` and in the Czech
explanation. A vector-store failure does not block sign-off.

Rebuild the derived caches from canonical FHIR:

```bash
docker compose --profile ingest run --rm ingest \
  python scripts/backfill_vectors.py --fhir-url http://iris-fhir:52773/fhir/r4 --include-feedback
```

## Docs

- `docs/IMPLEMENTATION_STATUS.md`: what is implemented, what is not, and what a hospital pilot
  still needs.
- `docs/adr/`: design decisions and rejected alternatives.
- `GLOSSARY.md`: terms used in the code and UI.
- `reports/README.md`: how to regenerate the evaluation.
- `AGENTS.md`: contributor and agent rules.

## Prior work

The XML adapter follows the parser fixes from the prior `slop-jak-brno` project. ADR-0003 records
what was reused and why. The rest of this repository is the two-stage pipeline, FHIR model,
review UI, and audit trail described above.

## License

MIT. See `LICENSE`.
