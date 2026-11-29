# AGENTS.md

## Project

`jipiti-hjb` is the FHIR-native backend and clinician review frontend for retrospective surgical
quality assessment. It ingests Czech NIS XML, sends the document text with a pseudonymous case id
to one configured decision model, and persists the resulting assessment as FHIR R4 resources in
IRIS. The backend does not de-identify free text.

The review UI lives in `frontend/` (Vite + React + the gov.cz design system). It shows the case as
one clinical document, opens evidence spans in a side panel, and records clinician decisions only
through sign-off. The UI is a demo shell: the mock practitioner is not authentication.

## Toolchain

Use the Astral tools:

- `uv` for the Python environment and dependency installation.
- `ruff` for linting and formatting.
- `ty` for type checking.
- `pytest` for tests.

Create the environment once:

```bash
uv sync --extra test
```

Run checks before calling work done:

```bash
uvx ruff check .
uvx ty check
uv run pytest -q
```

`uvx ty check` discovers `.venv` automatically. If it cannot resolve third-party imports, pass
the interpreter explicitly:

```bash
uvx ty check --python .venv/bin/python
```

Run `uvx ruff format .` before finishing. The tree is formatted with ruff.

The review UI uses npm and Vite:

```bash
cd frontend
npm ci
npm test
npm run build
```

Vite serves on `127.0.0.1:5174` during development and proxies `/api` to the backend. The
production nginx image proxies to `backend:8050`.

## Runtime configuration

The Python process uses `os.getenv`; it does **not** load `.env` itself. Docker Compose loads
`.env` from the repository root. For a local run, export the variables or load `.env` explicitly.

Required for assessment:

```text
JIPITI_AGENT_BASE
JIPITI_AGENT_KEY
```

Optional:

```text
JIPITI_AGENT_MODEL             default: Qwen/Qwen3-32B
JIPITI_AGENT_TIMEOUT_SECONDS   default: 120
JIPITI_DEMO_MODE               default: off; forces in-memory FHIR, skips vectors,
                               and seeds SYN-DEMO with a fixture model
JIPITI_DEMO_XML                default: data/cases/SYN-DEMO.xml
JIPITI_DEMO_CACHED             default: off; also seed the captured assessments in data/demo
JIPITI_DEMO_ASSESSMENTS        default: data/demo
```

`JIPITI_DEMO_MODE=1` is a credential-free workflow demo, not a grading path. It is explicit;
the default stays fail-closed.

FHIR persistence:

```text
JIPITI_FHIR_URL
JIPITI_FHIR_USER
JIPITI_FHIR_PASSWORD
JIPITI_FHIR_TIMEOUT_SECONDS
```

Without `JIPITI_FHIR_URL`, the API uses `InMemoryFhirRepository` and loses data on restart.

Never print, commit, or log secret values. `.env` is ignored by git.

## Architecture rules

- The pipeline is two-stage: extraction finds findings, then per-event classification grades
  each chain independently. The extraction prompt contains no Clavien-Dindo vocabulary; the
  classifier sees only one chain at a time with its full evidence.
- Stage 1 returns `FindingsOnly`: typed findings with verbatim citations, no grade.
- `assemble_events` groups findings into complication events deterministically: connected
  components of deviation/intervention findings via `target_finding_ids`. A cascade
  (fistula -> abscess -> septic shock) is one event; independent complications are separate
  events. Context findings never create an event.
- Stage 2 returns `Assessment` per event (`grade`, `candidate_grades`, `why`,
  `missing_information`, and an optional `decision` verdict from a typed-decision model).
  The per-event classifier receives the full chain payload including evidence quotes (`doc_id` + `quote` for every finding) and the context findings that may bear
  on it: context attached to that event, or attached to nothing. Context attached to a different
  event is withheld, and context never joins `finding_ids`. ADR-0007 keeps context out of events,
  the review UI and the sign-off worklist; it still informs the grader.
- `CaseAnalysis` carries findings plus events; `overall_grade` is the maximum across events;
  CCI is Slankamenac arithmetic over per-event grades (multi-event CCI works).
- `QualityAssessment` exposes `events` to the frontend: each event has `event_id`,
  `finding_ids`, and its own `Assessment`.
- Findings have only three kinds: `deviation`, `intervention`, `context`. Content is freetext.
- An event is open when its grade is unresolved, its candidate set has more than one grade, or
  it lists missing information. Every open event requires an `EventReview` (`confirmed`,
  `dismissed`, or `needs_information`) before sign-off. Context findings never create an event,
  stay in the assessment and FHIR, and are hidden from the review UI.
- Event reviews are stored as `urn:jipiti:event-review` Composition extensions; the AI draft is
  never mutated. `dismissed` and `needs_information` require a comment. A `confirmed` review may
  carry an optional per-event grade override for audit; it does not feed CCI or replace the
  case-level grade. Reviews are audit evidence, not a rule engine.
- The final grade remains case-level. Sign-off clears the AI event verdicts but preserves the
  clinician's event reviews.
- `GET /api/v1/cases` returns worklist summaries for the latest version of each case. It is the
  only list endpoint; do not add a parallel UI-only case store.
- `target_finding_ids` may point only to earlier findings, so the chain is a DAG by
  construction. Do not add a relation enum.
- Evidence is a verbatim quote plus document id. The pipeline resolves offsets against the source
  text. Unresolved quotes raise `ModelRetry`; after the retry cap the finding is kept and
  `ungrounded_evidence` is `true`. Never silently drop evidence.
- FHIR mapping: deviation -> `AdverseEvent`, intervention -> `Procedure`, context ->
  `Observation`; links use `urn:jipiti:target-finding`; evidence uses
  `urn:jipiti:evidence-document`.
- Per-event `Assessment` verdicts persist on the preliminary draft as `complication-event`
  Observations (`urn:jipiti:event-id`, `urn:jipiti:event-finding`; components
  `clavien-dindo-grade`, `grade-candidate-set`, `event-why`, `missing-information`), and reads
  reconstruct them from FHIR. Clinician-owned versions carry only the case-level grade; the
  current Composition is the newest by `(version, Composition.date)`.
- Structured output is a switch, not a doctrine (`JIPITI_AGENT_OUTPUT`). `native` sends the
  provider a JSON schema and is what a vLLM/LiteLLM gateway needs; `prompted` renders the schema
  into the prompt (`PromptedOutput`) for endpoints that reject `response_format`/tool choice,
  such as DeepSeek's hosted API. A vLLM front end rejects `PromptedOutput` outright with
  "System message must be at the beginning". Keep the same `FindingsOnly` and `Assessment`
  schemas and the evidence validator either way; the mode is recorded in `ModelProvenance`.
- The model runs on-premise (ADR-0008). Its identity is not an architectural constant: every
  assessment records `ModelProvenance` (`model_id`, `decision_model_id`, content-addressed
  `prompt_fingerprint`, endpoint origin, provider) as `Device` fields plus Composition
  extensions, and reconstruction from FHIR restores it. Never record credentials or full URLs
  with paths.
- A second, optional grader speaks `/v1/systemone` and returns probabilities, not text
  (ADR-0009). It may only widen `candidate_grades`; the LLM keeps the published grade, so
  disagreement is `Yellow` rather than an override. Do not give it a Green path or a
  tie-breaking vote before a Calibration fit and a BLIND report exist.
- Document text is untrusted input. The model has no tools, but injected text can still steer
  the grade. Clinician review is the only guard; do not describe the output as autonomous.
- Drafts stay `Yellow` or `Red` because no calibration artifact exists. Do not add a fake
  `Green` path or a `confirm` action for new drafts.
- Data splits follow ADR-0002: 100 Dev / 200 Calibration / 200 Blind Test, grade-stratified
  (seed 42). `scripts/evaluate_cases.py` defaults to `BLIND`.

## UI copy

- Never use em dashes (—), en dashes (–), or vertical dots (·) in UI strings, test
  expectations, or frontend components. Use a comma, colon, period, or separate elements.
  Write ranges with "až"; a plain hyphen is only for compound names.

## Tests and review

- Tests use a fake decision model and must never make provider calls.
- FHIR bundles are checked with `fhir.resources`; repository HTTP behavior is mocked. There is
  no live IRIS test in CI.
- Do not test with real patient data. `data/cases/SYN-DEMO.xml` is synthetic.
- For coding tasks, follow the `ponytail` skill: smallest complete change, delete dead code, and
  name anything deliberately skipped.
- Keep `README.md`, `GLOSSARY.md`, `docs/IMPLEMENTATION_STATUS.md`, and the ADRs in sync with the
  code. This repository records design decisions explicitly.
