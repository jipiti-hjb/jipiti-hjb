# AGENTS.md

## Project

`jipiti-hjb` is the FHIR-native backend for retrospective surgical quality assessment. It
ingests Czech NIS XML, sends the document text with a pseudonymous case id to one configured
decision model, and persists the resulting assessment as FHIR R4 resources in IRIS. The backend
does not de-identify free text.

There is no product web UI in this repository. The browser interface is FastAPI's Swagger UI at
`/docs`.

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
JIPITI_AGENT_MODEL             default: deepseek-flash
JIPITI_AGENT_TIMEOUT_SECONDS   default: 120
```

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

- The decision model is the only grading path. There is no keyword rule engine and no fallback
  grading.
- One call returns `DocumentAnalysis`: findings plus `Assessment` (`grade`, `candidate_grades`,
  `why`, `missing_information`).
- Findings have only three kinds: `deviation`, `intervention`, `context`. Content is freetext.
- `target_finding_ids` may point only to earlier findings, so the chain is a DAG by
  construction. Do not add a relation enum.
- Evidence is a verbatim quote plus document id. The pipeline resolves offsets against the source
  text. Unresolved quotes raise `ModelRetry`; after the retry cap the finding is kept and
  `ungrounded_evidence` is `true`. Never silently drop evidence.
- CCI is arithmetic over final grades only. There is no per-finding grade.
- FHIR mapping: deviation -> `AdverseEvent`, intervention -> `Procedure`, context ->
  `Observation`; links use `urn:jipiti:target-finding`; evidence uses
  `urn:jipiti:evidence-document`.
- The configured DeepSeek reasoning model rejects native JSON-schema output and forced
  tool choice. The adapter uses `PromptedOutput`. Keep the same `DocumentAnalysis` schema and
  evidence validator if the provider changes.
- Document text is untrusted input. The model has no tools, but injected text can still steer
  the grade. Clinician review is the only guard; do not describe the output as autonomous.
- Drafts stay `Yellow` or `Red` because no calibration artifact exists. Do not add a fake
  `Green` path or a `confirm` action for new drafts.

## Tests and review

- Tests use a fake decision model and must never make provider calls.
- FHIR bundles are checked with `fhir.resources`; repository HTTP behavior is mocked. There is
  no live IRIS test in CI.
- Do not test with real patient data. `data/cases/SYN-DEMO.xml` is synthetic.
- For coding tasks, follow the `ponytail` skill: smallest complete change, delete dead code, and
  name anything deliberately skipped.
- Keep `README.md`, `GLOSSARY.md`, `docs/IMPLEMENTATION_STATUS.md`, and the ADRs in sync with the
  code. This repository records design decisions explicitly.
