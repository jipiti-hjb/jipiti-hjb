---
status: accepted
---

# Event review and clinician sign-off

The two-stage pipeline grades complication events, not individual findings. The review UI keeps
one document stream and groups findings into event cards in the right rail. The event is the
review unit because it is the unit the model actually grades; a cascade of three findings is one
event and one grade.

An event is open when its grade is unresolved, its candidate set has more than one grade, or it
lists missing information. A clinician resolves an open event with `confirmed`, `dismissed`, or
`needs_information`. The last two require a comment. Sign-off requires a decision for every open
event and a case-level grade from the overall candidate set.

Event decisions are stored as `urn:jipiti:event-review` Composition extensions on the
clinician-owned version. A confirmed review may carry the clinician's per-event grade override;
it is audit evidence only and does not feed CCI. Dismissing an event does not re-run event
assembly or rewrite the AI draft. The final case grade remains case-level and the AI per-event
verdicts are cleared from the clinician version.

## Considered Options

- **Finding-level triage (the previous UI):** keep a model `triage` field on each finding. Rejected
  because the review unit no longer matches the grading unit and every finding would need a
  second, redundant definition of uncertainty.
- **Case-level sign-off only:** simplest, but loses the per-event audit trail and the rail has
  nothing meaningful to review.
- **Persist event verdicts on the final version:** rejected because the clinician's case grade can
  contradict the AI's per-event grades.

## Consequences

- `Finding` has no `triage`, and the extraction prompt has no review-confidence field.
- `ClinicianSignOff` carries `event_reviews` with an optional grade; `revise_assessment`
  validates open events.
- `CaseSummary.open_review_count` counts open events, not findings.
- Final and amended assessments expose no events. The UI groups findings client-side from
  `target_finding_ids` so the rail still renders, without AI verdicts.
