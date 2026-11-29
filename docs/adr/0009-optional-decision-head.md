---
status: accepted
---

# An optional decision head over `/v1/systemone`, merged as candidates

Stage 2 can run a second grader: a decision model that returns a probability distribution over
the Clavien-Dindo options for the same event payload, instead of generated text. It is reached
over Hugging Face's `/v1/systemone` HTTP contract (`state` + typed `questions` with
`instructions` and `criteria`), so the backend never depends on a vendor SDK. `laya` speaks its
own shape and gets a shim in `scripts/serve_laya.py`; the shim is the only Laya-specific
runtime. The default `JIPITI_DECISION_MODEL` names the checkpoint that shim serves, so an
endpoint with different weights still sets it explicitly.

## Considered Options

- **Replace the LLM grader with the decision model**: rejected. A decision model emits no text,
  and `Assessment.why` is a required, persisted field the clinician reads. Replacing the grader
  would either drop the rationale or template it as if it were clinical reasoning.
- **Use the decision model as a tie-breaker on disagreement**: rejected. A tie-breaker has to be
  more trustworthy than both graders; an uncalibrated head on Czech text is not, and nothing in
  the repository measured it.
- **Merge as candidates, LLM grade published (chosen)**: the LLM keeps the published grade and
  the head only widens `candidate_grades`. A disagreement therefore turns the case `Yellow`
  through the existing `reconcile` rule (`len(candidates) > 1` is ambiguous), which is a
  clinician choice rather than an arbitration.
- **Fail open when the head is unavailable**: rejected. The assessment would still record the
  head in its provenance while not having used it. A head failure is a `DecisionModelError`
  (502) instead.

## Consequences

- One source for the categories: the `criteria` sent to the head are `grading.GRADE_CRITERIA`,
  the same dict the LLM prompt is rendered from, so the two graders cannot drift apart.
- `Assessment.why` for a head verdict is generated from the distribution (`IIIb 0.66, IIIa
  0.30`), never prose. The clinician sees a second opinion labelled as a distribution.
- `ModelProvenance` gained `decision_model_id`, persisted as `urn:jipiti:decision-model-id` on
  the Device and Composition and reconstructed on read, so an assessment states which two
  models produced it.
- Candidate union is the only merge. There is no confidence-weighted vote and no per-grade
  arbitration. `alpha` thresholds the raw distribution; when the server returns its own
  conformal `prediction_set` that set wins, because re-thresholding a calibrated set in the
  client would silently discard it.
- Both graders are told the same rule set: the head's `instructions` carry
  `GRADE_EXCLUSIONS` and its `criteria` are `GRADE_CRITERIA`, the same texts that render the LLM
  prompt.
- `Assessment` is the classifier's own output schema, so an LLM could emit a `decision` object.
  It is stripped before storage; only a real decision head may produce that field.
- Calibration is untouched by this ADR. A head asked for a `choice` is not automatically
  calibrated on Czech clinical text; `route=auto`/Green remains unavailable until a Calibration
  fit and a BLIND report exist (`scripts/evaluate_events.py` supplies the per-event labels).
- The shim forces the `multilingual` checkpoint. Laya's router selects by script, so Czech
  (Latin) would otherwise be answered by the English checkpoint, which is confident and wrong
  on non-English input.
