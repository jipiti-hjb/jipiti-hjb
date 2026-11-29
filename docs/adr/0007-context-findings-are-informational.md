---
status: accepted
---

# Context findings are informational

Context findings describe the baseline, the operation, or the discharge. They are not deviations
or interventions, so `assemble_events` never puts them in a complication event and they are not
review tasks.

Context findings remain in the assessment and in FHIR. The review UI does not show them, does not
highlight their evidence, and does not count them in the worklist or in the sign-off progress.

## Consequences

- `revise_assessment` requires reviews for open events; events never contain context findings.
- `CaseSummary.open_review_count` counts open events, so context cannot block sign-off.
- The case page filters context findings out of the document highlights and the event rail.
- The model can keep returning context findings for audit and FHIR mapping without blocking a
  clinician's sign-off.
