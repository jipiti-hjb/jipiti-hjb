# Core implementation status

This records exactly what the current backend increment implements. It distinguishes executable
mechanisms from capabilities that require clinical data, trained artifacts, or extra hardening.

## Evaluation status

The deterministic structural check scores 91.5% exact on the synthetic BLIND split (n=200). The
full two-stage pipeline's latest internal runs are around 90% case-level agreement, but that
result is unpublished and not reproducible from this repository without a provider run. The
synthetic labels are not clinical validation. The retired single-call report artifacts are not
part of the current tree.

## Implemented and tested

- Czech NIS ingestion with stable document ids, relative offsets, duplicate/metadata handling,
  and source-text preservation.
- Explicit credential-free demo mode (`JIPITI_DEMO_MODE=1`): in-memory FHIR, no vectors, and a
  fixed fixture for the synthetic `SYN-DEMO` case. With `JIPITI_DEMO_CACHED=1` it also seeds the
  captured assessments in `data/demo`, including the multi-event `SYN-9904` case. It is a workflow
  demo, not a grading path; the live API remains fail-closed without a configured model.
- A two-stage decision-model boundary: Stage 1 extracts `FindingsOnly` (typed findings with
  verbatim citations, no grade); `assemble_events` groups them into complication events
  deterministically (connected components via `target_finding_ids`); Stage 2 classifies each
  event independently with the full CDC rubric, the chain's evidence quotes, and the context
  findings that may bear on it (context attached to that event, or attached to nothing; context
  attached to a different event is withheld so events stay independent). Context never joins
  `finding_ids`. The core imports without the optional agent dependency; the model is
  enabled only by explicit `JIPITI_AGENT_*` configuration and the API fails closed with `503`
  otherwise.
- Structured output is selectable (`JIPITI_AGENT_OUTPUT=native|prompted`): native JSON schema
  for a vLLM/LiteLLM gateway, prompted JSON for endpoints that reject `response_format` and
  forced tool choice. Both stages use the same `FindingsOnly` and `Assessment` schemas and the
  evidence validator; the chosen mode is persisted in `ModelProvenance` as
  `urn:jipiti:structured-output`. The default is `native`, because prompted JSON fails on a
  vLLM front end with "System message must be at the beginning".
- Event grouping is deterministic: a cascade (fistula -> abscess -> septic shock) is one event
  because its findings link through `target_finding_ids`; independent complications are
  separate events. Context findings never create an event.
- `CaseAnalysis` carries findings plus events. `overall_grade` is the maximum across events
  (CDC convention). CCI is Slankamenac arithmetic over per-event grades, so multi-event CCI
  works (e.g., IIIa + I = 27.6).
- `QualityAssessment` exposes `events` to the frontend: each event has `event_id`,
  `finding_ids`, and its own `Assessment`. A preliminary draft persists each event's `Assessment`
  as a `complication-event` Observation carrying the grade, the candidate set, `why`, the missing
  information, and references to its finding resources; reads reconstruct the exact per-event
  verdicts from those Observations. Clinician-owned versions carry only the case-level grade and
  expose no events.
- Preliminary draft ids include a content hash, so a changed forced re-assessment creates a new
  draft instead of rewriting the v1 draft that a final may reference.
- Three finding kinds only: `deviation`, `intervention`, and `context`. Content is freetext;
  there are no clinical sub-kind enums.
- `target_finding_ids` links each finding to earlier findings, so the chain is a DAG by
  construction. Context findings may attach to a deviation/intervention or float freely.
- An event is open when its grade is unresolved, its candidate set has more than one grade, or
  it lists missing information. Sign-off requires an `EventReview` for every open event;
  context findings never create an event and do not block sign-off. Reviews are persisted as
  `urn:jipiti:event-review` Composition extensions and never mutate the AI draft. A confirmed
  review may carry an optional per-event grade override for audit. The final grade remains
  case-level; event grades do not feed CCI or replace the case-level grade.
- Verbatim evidence quotes are resolved against the cited `DocumentReference` text. Unresolved
  quotes raise `ModelRetry` in the agent validator; after the retry cap the finding is kept and
  flagged as ungrounded, never silently dropped. `QualityAssessment.ungrounded_evidence` exposes
  that flag, and the Czech explanation says citations could not be verified.
- FHIR R4 source bundles and immutable preliminary/final/amended Quality Assessment resources.
  A deviation maps to `AdverseEvent`, an intervention to `Procedure`, and a context finding to
  `Observation`; links use `urn:jipiti:target-finding` and evidence uses
  `urn:jipiti:evidence-document`. Event assessments persist as `complication-event` Observations
  and reconstruct from them; a preliminary bundle whose findings imply events but lacks those
  Observations is rejected as corrupt rather than served with empty verdicts.
- Metric Observations for the overall grade, CCI, traffic light, explanation, `why`, and each
  `missing_information` item. Grade `0` with no deviation findings writes no `AdverseEvent`.
  AIAST on the draft, standard Composition replacement links, and separate AI/clinician
  Provenance.
- Reconstruction of the current assessment and source case context from FHIR itself, including
  findings, evidence, and event grouping, for sign-off and the frontend. The in-memory test
  repository likewise stores FHIR resources, not a parallel clinical object model.
- Typed FastAPI endpoints for assessment, worklist summaries, current state, history, case
  context, clinician sign-off, and case-to-case vector similarity.
- Strict-offline local E5 embeddings with an IRIS-managed, derived HNSW vector cache populated
  automatically after ingestion and rebuildable from canonical FHIR documents.
- Automatic clinician feedback RAG loop over a derived, rebuildable IRIS HNSW table
  (`Jipiti.FeedbackRagCache`, `FeedbackRagHNSWIdx`): `POST /api/v1/cases/{case_id}/sign-off`
  automatically indexes clinician-verified approvals and overrides (excluding `BLIND` split cases
  during retrieval by default), Stage 2 event classification injects matching precedents via
  `similar_clinician_verified_cases` while Stage 1 stays untouched, `QualityAssessment.rag_precedents`
  and `explanation_cs` surface applied precedents, `GET /health` and `GET /api/v1/rag/feedback`
  expose cache status/entries, and `scripts/backfill_vectors.py --include-feedback` rebuilds the
  table from canonical `final`/`amended` FHIR Compositions.
- Model provenance on every assessment: the model id, a content-addressed prompt fingerprint
  (sha256 of both instruction texts), the endpoint origin (scheme and authority only, never
  credentials or paths) and the provider kind are stored as `Device` fields
  (`deviceName`, `version`, extensions) plus Composition extensions, reconstructed on read, and
  reported by `/health`. A clinician-owned version still records which model authored the draft
  it replaced.
- ADR-0008 model selection: a general-purpose on-premise multilingual model
  (`Qwen/Qwen3-32B` default) rather than a hosted gateway or a medical-specialised model, with
  quote fidelity as the primary acceptance metric.
- Optional decision head (ADR-0009): a typed-decision model reached over the `/v1/systemone`
  HTTP contract grades the same event payload and returns a probability distribution instead of
  text. It only widens `candidate_grades`; the LLM keeps the published grade, so a disagreement
  becomes `Yellow` through the existing reconciliation rule. `Assessment.why` for a head verdict
  is generated from the distribution, never prose. A head failure is a `DecisionModelError`
  rather than a silently dropped second opinion, and `ModelProvenance.decision_model_id`
  records it. `scripts/serve_laya.py` serves Laya behind the same contract with the
  `multilingual` checkpoint forced (the router would otherwise pick English for Latin-script
  Czech).
- `scripts/evaluate_events.py` scores per-event grades against adjudicated event labels
  (`data/event_labels.jsonl`, one record per case, an empty list meaning "no complication").
  Events are matched by overlapping verbatim evidence spans rather than by the model's
  `event_id`/`finding_id`, which are regenerated on every run; it reports event recall and
  precision, grade accuracy, candidate-set coverage, abstentions, dangerous under-calls and
  case-level agreement. A labelled quote that does not resolve against the stored text is a
  label error, never a silent miss.
- ADR-0002 data splits: 100 Dev / 200 Calibration / 200 Blind Test, grade-stratified
  (seed 42), with `scripts/evaluate_cases.py` defaulting to the Blind split.

## Contract for future backend work

The decision model is the only grading path. There is no keyword rule engine to fall back on.
Any new provider or prompt version must preserve the two-stage `FindingsOnly` / per-event
`Assessment` boundary and the evidence-retry behavior, and must be recorded in provenance
before clinical use. Sending clinical text to a hosted provider requires explicit privacy and
data-processing approval.
Document text is untrusted input: the model has no tools, but injected text can still steer the
grade, and clinician review is the only guard.

Multi-event CCI is implemented: each `EventAssessment` carries its own grade on the preliminary
draft, and CCI is Slankamenac arithmetic over the per-event grades. On clinician sign-off only
the clinician's case-level grade is persisted and the AI per-event verdicts are cleared, so CCI
recomputes from the selected grade without contradictory event grades. The current assessment is
the newest Composition by `(version, Composition.date)`, so a repeated assessment serves the
newer draft instead of the older one.

Preliminary bundles written before this change lack the event Observations and are rejected as
corrupt; they must be re-assessed. There is no silent migration.

Without a calibration artifact the service deliberately returns `Red` for a single grade and
`Yellow` for an unresolved or ambiguous grade.

The `Jipiti.VectorCache` HNSW cache is derived from canonical FHIR DocumentReference state and
is never a separate clinical source of truth. It stores no raw clinical document text. A
backfill is idempotent and can rebuild the cache after model or index changes. Production-like
volume testing and explicit model-version migration still need to run on the target IRIS
Community/Enterprise configuration.

## Mandatory before a hospital pilot

1. **Authentication and authorization:** replace persona selection with OIDC/OAuth2 and
   Practitioner-scoped permission checks. Do not accept posted practitioner strings as proof
   of identity. Add role/ward audit policies and clinician-amendment concurrency control.
2. **Transport/deployment:** TLS termination, restricted network binding, security headers,
   IRIS secrets management, and no demo IRIS superuser credentials in application config.
3. **Clinical validation:** real Dev/Calibration/Blind-Test performance and error analysis by
   surgical specialty and grade, especially sparse IVa/IVb/V. Verify the model's findings,
   negation handling, missing-information behavior, and evidence grounding against
   clinician-adjudicated cases.
4. **FHIR and interoperability verification:** validate the exact profiles/extensions against
   the target IRIS FHIR R4 version. The test suite validates the FHIR R4B model from
   `fhir.resources`; a manual Docker/IRIS smoke test of the synthetic demo passed, but CI has
   no live IRIS test. Add and load-test the production FHIR SQL Builder projection for
   `/analytics/summary`; do not treat the in-memory repository as durable storage.
5. **Automated leakage gate:** fail CI when Blind-Test ids appear in prompt examples, fitting
   inputs, calibration artifacts, or derived vector indexes.
6. **Authoritative security/privacy work:** DPIA-equivalent assessment, retention/deletion
   policy, access logging, applicable clinical-safety and MDR review before diagnostic claims.
7. **Pinned model artifacts:** the model id, prompt fingerprint and endpoint are recorded per
   assessment, but a served id can be re-pointed to new weights. Record the container image
   digest and weights hash in the deployment register so an assessment can be reproduced.

Store authentication, security headers, production analytics, DSPy optimization, and trained local
language models are deliberately not claimed. The review UI is a demo shell; its mock practitioner
is not authentication. The pipeline is an evidence-marking demonstrator, not a validated
diagnostic model.
