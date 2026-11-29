---
status: accepted
---

# Finding triage and persisted clinician review

The decision model now marks each finding as `green` or `yellow`. A green finding is clear and
relevant to the assessment. A yellow finding is uncertain enough that a clinician must decide
before the assessment is signed off. The default is `yellow`, so a model that omits the field
cannot silently skip review.

The clinician's decision is a separate `FindingReview` with one of `confirmed`, `dismissed`, or
`needs_information`, plus a comment, practitioner reference, and timestamp. Every yellow finding
requires a review before sign-off. `dismissed` and `needs_information` require a comment. Reviews
are stored as repeated `urn:jipiti:finding-review` extensions on the final or amended
`Composition`; the preliminary AI draft is not modified. Finding triage is stored as
`urn:jipiti:finding-triage` on the finding resource.

The overall Clavien-Dindo grade remains case-level. Reviews are audit evidence and an explicit
human decision, not a rule engine and not a per-finding grade. A service-level edit is a new
Composition version with a clinician `Provenance` record.

## Considered Options

- **Per-finding grade and recomputed CCI**: rejected. The decision model has one case-level
  grade, and CCI is arithmetic over final grades. A per-finding grade would create a second
  grading path without a validated contract.
- **Mutate the preliminary findings in place**: rejected. It destroys the AI draft needed for
  audit and disagreement analysis.
- **Store reviews as a JSON string in one extension**: rejected. Repeated structured extensions
  are readable by other FHIR tooling and do not require a private parser.
- **Separate `Provenance` resources per review**: a valid future direction for a full audit
  projection, but it adds a second reconstruction path. The Composition extension is enough for
  this increment.

## Consequences

- `ClinicianSignOff` carries the reviews; the service stamps identity and time and rejects
  unknown, duplicate, or missing yellow reviews.
- `GET /api/v1/cases` returns worklist summaries, including the number of yellow findings that
  still need a decision.
- The review UI can show each finding's evidence, the model's triage, and the clinician's
  decision without a parallel clinical store.
