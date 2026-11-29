---
status: superseded by ADR-0005
---

# Typed findings, chained context, and one decision model for grading

We replace the deterministic Layer 2 rule engine from ADR-0002 with a typed extraction and
decision model. Every extracted item is a **Finding** with one of three top-level kinds:
`deviation`, `intervention`, or `context`. `content` is freetext Czech clinical text. There are
no clinical sub-kind enums (`bleeding`, `leak`, `drug`, `surgery`, `organ_support`, ...), because
any such list is non-exhaustive and silently caps recall. Findings link through
`target_finding_ids` to earlier findings, so a cascade is an explicit DAG instead of an implicit
`causal_group` string. The same model call returns the **Clavien-Dindo Grade**, its `why`
reasoning, and `missing_information`, so extraction and grading cannot drift into separate,
contradictory prompts.

## Considered Options

- **Keep the deterministic rule engine (ADR-0002 Layer 2)**: rejected. The rules are a Czech
  keyword base (`revize`, `ATB`, `drenaz`, `revize v CA`, ...) that hard-codes one hospital's
  phrasing and one surgical specialty. It cannot represent a clinically relevant finding that is
  absent from the keyword list, and it cannot explain a grade beyond the matched rule string.
- **Clinical sub-kind enums on findings**: rejected. `bleeding`, `leak`, `drug`, `surgery`, and
  `organ_support` look exhaustive in a demo and are not. A closed enum forces every unlisted
  presentation into `other`, which is a recall ceiling disguised as type safety.
- **A separate judge or verifier agent after extraction**: rejected for this increment. Two
  prompts over the same text double latency and create a second place for the grade to disagree
  with the findings. Evidence validity is a mechanical check (does the quote occur in the cited
  document?), not a second clinical opinion.
- **Deterministic CCI arithmetic and triage calibration inside the model**: rejected. CCI is a
  fixed formula over the final grades, and calibration needs a cohort artifact that does not
  exist yet. Neither belongs in the LLM output.

## Consequences

- `DocumentAnalysis` carries `findings` plus the existing `Assessment` (`grade`,
  `candidate_grades`, `why`, `missing_information`). One agent configuration produces all of it.
- `Finding` carries `finding_id`, `kind`, freetext `content`, `why`, `day_offset`, `evidence`,
  and `target_finding_ids`. `why` explains why the finding matters and why it links to its
  targets; there is no relation enum.
- Links point only to earlier findings in the same decision pass. That makes the chain a DAG
  by construction, so no separate cycle check is needed.
- A `context` finding may attach to a deviation or intervention, or float freely in the chain.
  Nothing requires every context item to have a target.
- A non-zero grade must be supported by at least one deviation or intervention finding. Grade
  `0` cannot contain either; it may contain context findings or none at all.
- Evidence is emitted as `(doc_id, verbatim quote)`. The pipeline resolves offsets against the
  stored `DocumentReference` text and raises `ModelRetry` when a quote does not resolve. After
  the retry cap the finding is kept and flagged as ungrounded, never silently dropped (the
  omission-bias failure recorded in ADR-0002). A structurally invalid model output still fails
  the request instead of producing an assessment.
- The rule engine, `Deviation`/`Intervention` category enums, `causal_group` collapse, and
  `rule_reason` leave the grading path. FHIR mapping keeps `Composition`, `Observation`,
  `AdverseEvent`, and `Provenance`; finding links become explicit references between the mapped
  resources instead of `urn:jipiti:rule-reason`.
- Grade `0` remains representable without an `AdverseEvent`. `why` and `missing_information` are
  stored as `Observation` values so the clinician sees the same reasoning the model produced.
- This ADR makes no claim of calibrated probability or validated extraction accuracy. The
  fail-closed `Red` default stays until a calibration artifact exists.
