# Core implementation status

This records exactly what the first backend increment implements. It distinguishes executable
mechanisms from capabilities that require clinical data, trained artifacts, or extra hardening.

## Implemented and tested

- Czech NIS ingestion with stable document ids, relative offsets, duplicate/metadata handling,
  and source-text preservation.
- Layer 0/1 reference path: section quarantine, full and discharge-masked perspectives,
  disagreement reporting, post-hoc fuzzy evidence-span alignment, and no `ModelRetry` loop.
- Specialty-independent deterministic rules for therapeutic escalation, CA/LA/intrinsics,
  ambiguity `{IIIa, IIIb}`, mortality, organ support, causal-cascade consolidation, and CCI.
- Fail-closed workflow without a calibration artifact; no bogus probability is produced.
- FHIR R4 source bundles and immutable preliminary/final/amended Quality Assessment resources.
- Metric Observations, no AdverseEvent for overall grade `0`, AIAST on the draft, standard
  Composition replacement links, and separate AI/clinician Provenance.
- Reconstruction of the current assessment from FHIR itself (including evidence and procedure
  metadata) for sign-off. The in-memory test repository likewise stores FHIR resources, not a
  parallel clinical object model.
- Typed FastAPI endpoints for assessment, current state, history, clinician sign-off, and
  case-to-case vector similarity.
- Strict-offline local E5 embeddings with an IRIS-managed, derived HNSW vector cache populated
  automatically after ingestion and rebuildable from canonical FHIR documents.
- Optional OpenAI-compatible AI second read with provider/model comparison, strict JSON output,
  verbatim quote grounding, ungrounded-quote rejection, a deterministic baseline, and server-only
  credentials. AI findings are presentation-only and never mutate the clinical assessment.
- Dockerized React clinical review frontend with evidence highlighting, sign-off, similar cases,
  and an AI comparison panel.

## Contract for future backend work

The reference extractor is intentionally deterministic and conservative. It demonstrates the
architecture end-to-end; it is **not** a claim that regex extraction is sufficient for real-world
surgical complication detection. The eventual DSPy/Pydantic-AI extractor must use the same
`CandidateEvent` output boundary and preserve the same full/masked disagreement signals.
Any hosted provider, including an offline Dev-split prompt optimizer, requires an explicit
privacy/zero-egress decision and approval before clinical text is sent anywhere. The optional AI
second read is inert unless an operator explicitly sets `JIPITI_AI_BASE_URL`; it sends only
synthetic/de-identified document text and never writes an AI grade to FHIR.

A calibration artifact must record its calibration cohort and split provenance. The API does
not invent a reasonable-looking default model or a benchmark score. Severe grades require
pass agreement, grounded evidence, and deterministic safety-net agreement before Green is
permitted. Validate Red-rate and final clinician workload on the calibration cohort before
deploying any green threshold.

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
   surgical specialty and grade, especially sparse IVa/IVb/V. Verify the cascade/negation and
   missing-anesthesia logic against clinician-adjudicated cases.
4. **FHIR and interoperability verification:** validate the exact profiles/extensions against
   the target IRIS FHIR R4 version. Add and load-test the production FHIR SQL Builder projection
   for `/analytics/summary`; do not treat the in-memory repository as durable storage.
5. **Automated leakage gate:** fail CI when Blind-Test ids appear in prompt examples, fitting
   inputs, calibration artifacts, rules fixtures, or derived vector indexes.
6. **Authoritative security/privacy work:** DPIA-equivalent assessment, retention/deletion
   policy, access logging, applicable clinical-safety and MDR review before diagnostic claims.

Store authentication, security headers, production analytics, DSPy optimization, and trained local
language models are deliberately not claimed. The included AI comparison is an evidence-marking
demonstrator, not a validated diagnostic model.
