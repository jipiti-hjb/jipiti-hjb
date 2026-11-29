---
status: accepted
---

# FHIR R4 Quality Assessment model in InterSystems IRIS

> The finding-level mapping and the grading path are amended by
> [ADR-0004](0004-typed-findings-and-decision-model.md). The FHIR-as-source-of-truth and
> no-shadow-tables decisions remain in force.

We store each retrospective **Quality Assessment** in InterSystems IRIS as standard HL7 FHIR R4 resources: `Composition`, `Observation`, `0..N` `AdverseEvent`, and `Provenance`. IRIS FHIR R4 is the single source of truth without parallel custom `Clinical.*` shadow tables. IRIS FHIR SQL Builder projects these records for department analytics. Legacy hospital XML files enter through an isolated ingestion adapter (`Patient`, `Encounter`, `Procedure`, `DocumentReference`) built on the parser fixes from `slop-jak-brno`. This adapter keeps a clean boundary for direct hospital XML feeds.

## Considered Options

We evaluated and rejected these alternatives:

- **Primary `AdverseEvent` per Case with in-place overwrite (as in `slop-jak-brno`)**: `AdverseEvent` cannot represent **Clavien-Dindo Grade** `0` ("no complication") and lacks a document structure. In-place overwrites also erase the original AI draft needed for audit and disagreement metrics.
- **FHIR `Claim` resource**: HL7 FHIR R4 defines `Claim` for insurance billing. Using `Claim` for clinical quality grading breaks interoperability and misleads FHIR reviewers.
- **Parallel custom `Clinical.*` SQL tables beside FHIR**: Dual write paths duplicate state and fragment the data model. IRIS FHIR SQL Builder already projects FHIR `Observation` resources to SQL directly.

## Consequences

- Each AI-drafted **Quality Assessment** writes a `preliminary` `Composition` resource (`.meta.security = AIAST`, `author = Device/cdc-ai-pipeline`) and a first `Provenance` record. Discrete `Observation` resources store the overall **Clavien-Dindo Grade**, CCI, and **Traffic Light**. Each deviation finding maps to an `AdverseEvent` with a verbatim `DocumentReference` span; grade `0` with no deviation findings writes no `AdverseEvent`.
- When a clinician selects a candidate, fixes a grade, or later amends the assessment, the original AI draft stays immutable through FHIR `_history` and `relatesTo: replaces`. The finalized `Composition` and `Observation` resources change to `final`, set `author` and `attester` to `Practitioner/{doctor}`, and add a clinician `Provenance` record. Later clinician revisions create an `amended` version with another `Provenance` record. Rerunning the AI assessment never overwrites clinician-owned records.
- For the hackathon demo, practitioner identifiers are posted as plain references. No `Practitioner` personas are seeded by the bootstrap script, and this is not authentication.
- All backend reads and writes use IRIS over HTTP `/fhir/r4` to avoid the 8-connection DB-API limit in Community Edition. IRIS FHIR SQL Builder projects finalized and draft `Observation` resources for the `/analytics/summary` care-quality dashboard.
