---
status: accepted
---

# Neuro-symbolic extraction, dual-pass verification, and low-DOF calibrated triage

> Layer 2 and the calibrated triage in this ADR are superseded by
> [ADR-0004](0004-typed-findings-and-decision-model.md). The historical split, evidence, and
> leakage rules remain relevant.

We split retrospective Clavien-Dindo grading into four decoupled layers across a 100-case Dev, 200-case Calibration, and 200-case Blind Test split:

- **Layer 0 (FHIR hygiene)**: Deterministic preprocessing quarantines document sections into `[INDEX_OP]`, `[FAMILY_HISTORY/RA]`, `[POSTOP_*]`, and `[DISCHARGE_SUMMARY]`.
- **Layer 1 (dual-perspective extraction)**: The extractor pulls atomic clinical predicates across the full chart from two perspectives. DSPy tunes instructions offline on the 100-case Dev split with discharge summaries masked. Pydantic-AI enforces runtime schemas and invariants without tools, and a post-hoc step aligns text spans with fuzzy matching.
- **Layer 2 (deterministic rule engine)**: A specialty-independent rule engine computes **Clavien-Dindo Grades** and CCI. It emits explicit **Candidate Sets** when ambiguity exists and runs a high-recall safety net for false negatives.
- **Layer 3 (calibrated triage)**: A calibrated logistic correctness model $\hat{q}(x)$ with four features and clustered conformal prediction fits on the 200-case Calibration split. It sets `Green`, `Yellow`, and `Red` thresholds for evaluation on the 200-case Blind Test split.

## Considered Options

We evaluated and rejected these alternatives:

- **5-model Frank and Hall ordinal classifier with Platt calibration on a 50/20/30 split**: Red-team analysis exposed five flaws. Severe class sparsity (`IVa` $n=15$, `IVb` $n=10$, `V` $n=2$) produces EPV $<1.0$ and pigeonhole zeros across three splits. Training on the DSPy training split causes stacking leakage, and the classifier creates circularity over deterministic Clavien-Dindo rules. It also relies on pancreatic workflow shortcuts (`num_operative_protocols`) and invalid independence assumptions when combining dependent complications.
- **Single-pass extractor with a quote-only skeptical verifier LLM**: A quote-only verifier cannot detect false negatives, such as omitted complications or death. It also loses the section and timing context needed to separate index-operation anesthesia or prophylaxis from true complications.
- **Strict verbatim substring checks with Pydantic-AI `ModelRetry`**: Minor Czech formatting differences (`\r\n`, non-breaking spaces, line wraps) trigger retry loops. Those loops multiply latency by 2 to 4 times and cause omission bias, where models drop valid events to pass validation.
- **Full DSPy `MIPROv2` few-shot compilation on 250 full-stay pancreatic cases**: Tuning demonstrations against the synthetic bank of 142 discharge-summary sentences overfits the prompt distribution. That overfitting hurts transfer to unseen surgical specialties.

## Consequences

- **Dual-perspective passes**: Pass A reads the full chronological stay. Pass B reads primary notes with discharge summaries masked plus the terminal outcome block. Comparing both passes breaks discharge-summary shortcuts, exposes cross-document contradictions, and provides a logit-free agreement feature.
- **Deterministic rule mapping**: Rules follow standard Clavien-Dindo and CCI semantics without statistical shrinkage on rare classes (`IVa`, `IVb`, and `V`) or unseen surgical specialties.
  - A single evolving causal cascade (for example, fistula $\to$ abscess $\to$ septic shock) collapses into one **Complication Event** at its peak grade.
  - Independent complications stay separate and combine through Slankamenac's CCI formula.
  - When anesthesia is omitted, modality-intrinsic non-GA procedures (endoscopy, embolization, PTD) resolve to `IIIa` with a footnote.
  - Without stated anesthesia, ambiguous procedures (`revize`, `drenáž`) emit a `Yellow` `{IIIa, IIIb}` **Candidate Set**.
  - Documented drugless deviations (biochemical leak, subfebrilie) map to `I`, or to a `Yellow` `{0, I}` **Candidate Set** when Pass A and Pass B disagree.
  - Ambiguity **Candidate Sets** compose exactly under `max(events)`.
- **Post-hoc fuzzy span alignment**: A deterministic step resolves `(doc_id, char_start, char_end)` offsets after extraction. The pipeline raises `ModelRetry` for an unresolved quote; after the retry cap it keeps the finding, clears the offsets, and flags it as ungrounded instead of dropping it.
- **Calibration split (`n=200`)**: This split fits a low-DOF correctness model $\hat{q}(x)$ with four specialty-invariant features and 3-cluster conformal prediction (`{0, I}`, `{II, IIIa, IIIb}`, `{IVa, IVb, V}`). The 200-case sample provides tight Clopper-Pearson bounds. Grades `IVa`, `IVb`, and `V` show `Green` only when Pass A and Pass B agree unanimously, all quotes align, and the deterministic safety net agrees. Otherwise, the pipeline forces them to `Red`.
