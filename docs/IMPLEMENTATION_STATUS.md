# Core implementation status

This records exactly what the current backend increment implements. It distinguishes executable
mechanisms from capabilities that require clinical data, trained artifacts, or extra hardening.

## Implemented and tested

- Czech NIS ingestion with stable document ids, relative offsets, duplicate/metadata handling,
  and source-text preservation.
- A two-stage decision-model boundary: Stage 1 extracts `FindingsOnly` (typed findings with
  verbatim citations, no grade); `assemble_events` groups them into complication events
  deterministically (connected components via `target_finding_ids`); Stage 2 classifies each
  event independently with the full CDC rubric and the chain's evidence quotes, returning an
  `Assessment` per event. The core imports without the optional agent dependency; the model is
  enabled only by explicit `JIPITI_AGENT_*` configuration and the API fails closed with `503`
  otherwise.
- Structured output uses prompted JSON (`PromptedOutput`) for both stages, not provider-native
  JSON schema: the configured DeepSeek reasoning model rejects `response_format` json_schema and
  forced tool choice. The same `FindingsOnly` and `Assessment` schemas and the evidence
  validator still apply.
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
7. **Model provenance:** store the model identifier, prompt version, and provider endpoint in
   the AI `Provenance` record so a draft can be reproduced or audited.

Store authentication, security headers, production analytics, DSPy optimization, and trained local
language models are deliberately not claimed. The review UI is a demo shell; its mock practitioner
is not authentication. The pipeline is an evidence-marking demonstrator, not a validated
diagnostic model.
