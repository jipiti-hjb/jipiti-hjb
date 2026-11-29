---
status: accepted
---

# Context findings are informational

Context findings describe the baseline, the operation, or the discharge. They do not describe a
complication or an intervention, so they are not review tasks. A yellow deviation or intervention
still requires a clinician decision before sign-off; a yellow context finding does not.

Context findings remain in the assessment and in FHIR. The review UI does not show them, does not
highlight their evidence, and does not count them in the worklist or in the sign-off progress.

## Consequences

- `revise_assessment` rejects a missing review only for yellow deviation and intervention findings.
- `CaseSummary.open_review_count` counts only yellow deviation and intervention findings.
- The case page filters context findings out of the document highlights and the finding rail.
- The model can keep returning context findings for audit and FHIR mapping without blocking a
  clinician's sign-off.
