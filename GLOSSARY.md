# Surgical Care Quality Assessment

This context covers the retrospective review of completed surgical hospitalizations to identify postoperative complications and grade their severity on the Clavien-Dindo scale. It produces clinician-verified records for hospital quality audits and reporting.

## Language

**Case**:
A completed surgical hospitalization with its full chronological sequence of **Clinical Documents**, reviewed retrospectively to assess care quality.
_Avoid_: Episode, stay, patient, chart

**Clinical Document**:
A single source record in a **Case** that provides verifiable clinical evidence. Examples include an operative protocol, daily progress note, imaging report, microbiology result, and discharge summary.
_Avoid_: Note, attachment, file

**Deviation**:
A documented postoperative departure from the expected course of recovery in a **Case**. It excludes baseline comorbidities, family history, expected index-operation findings, and self-limited routine symptoms.
_Avoid_: Symptom, finding, abnormality

**Intervention**:
A therapeutic escalation taken in response to a **Deviation**. It covers allowed bedside care, targeted medication, invasive procedures, and ICU organ support, and it excludes routine prophylaxis.
_Avoid_: Treatment, action, therapy

**Evidence Span**:
A verbatim text excerpt from a specific **Clinical Document**. It supports a **Deviation**, an **Intervention**, a **Context Finding**, or the documented absence of a discriminating clinical fact.
_Avoid_: Quote, snippet, citation

**Finding**:
A single extracted statement from a **Clinical Document**, typed as a **Deviation**, an **Intervention**, or a **Context Finding**. Its `content` is freetext; it carries verifiable **Evidence Spans** and optional links to earlier findings.
_Avoid_: Claim, event, item, entity

**Finding Triage**:
The model's own, non-clinical estimate of whether a **Finding** needs a human decision: `green` for clear and relevant, `yellow` when relevance or interpretation is uncertain. It is not a grade and not a confidence percentage.
_Avoid_: Confidence, probability, severity

**Finding Review**:
A clinician's auditable decision on a **Finding**: `confirmed`, `dismissed`, or `needs_information`, with a comment and practitioner identity. A **Yellow** finding requires a review before **Clinician Sign-Off**; reviews never modify the original AI draft.
_Avoid_: Override, correction, annotation, label

**Finding Kind**:
One of `deviation`, `intervention`, or `context`. The kind is the only clinical type on a **Finding**; there are no sub-kinds such as bleeding, leak, or drug.
_Avoid_: Category, label, class

**Finding Chain**:
The directed acyclic graph formed by a **Finding**'s `target_finding_ids` links to earlier findings. It expresses causal and contextual relations without a relation enum.
_Avoid_: Cascade, graph, timeline

**Context Finding**:
A **Finding** of kind `context` that records a clinically relevant fact which is neither a **Deviation** nor an **Intervention**, such as a comorbidity, baseline state, anatomy, or care constraint. It may attach to another finding or stand alone.
_Avoid_: Note, background, metadata

**Missing Information**:
A discriminating clinical fact that a **Case Analysis** could not establish from the available **Clinical Documents**, for example anesthesia modality. It is reported alongside the grade instead of being converted into a retry or a silent default.
_Avoid_: Gap, uncertainty, low confidence

**Complication Event**:
A postoperative occurrence in a **Case** assembled from a connected **Finding Chain** of
deviation and intervention findings. A causal cascade (fistula -> abscess -> septic shock) is
one event; independent complications are separate events. Each event carries its own
**Clavien-Dindo Grade**, the **Evidence Spans** of its findings, and optionally a
**Decision Verdict**.
_Avoid_: Complication, occurrence, claim, adverse event

**Clavien-Dindo Grade**:
An ordinal severity grade (`0`, `I`, `II`, `IIIa`, `IIIb`, `IVa`, `IVb`, `V`) determined by the most invasive **Intervention** required for a **Complication Event**. The **Case** grade is the highest grade across all **Complication Events**, or `0` when none occur.
_Avoid_: Score, rating, CDC

**Decision Verdict**:
What a typed-decision model returned for one **Complication Event**: its model id, its chosen
grade, its candidate set, a confidence and the probability of every grade. It is stored on the
event, never merged into the **Clavien-Dindo Grade** unless the candidate set includes it.
_Avoid_: Second opinion, vote, score

**Comprehensive Complication Index (CCI)**:
A continuous `0-100` morbidity measure for a **Case**. It is Slankamenac arithmetic over the **Clavien-Dindo Grades** of all **Complication Events**, so multi-event cases combine correctly.
_Avoid_: Total grade, cumulative score

**Traffic Light**:
A three-state review indicator (`Green`, `Yellow`, `Red`) that guides a clinician to choose among candidate **Clavien-Dindo Grades** or manually resolve a conflict or gap. It always pairs the state with explicit Czech text about the evidence instead of raw percentages.
_Avoid_: Confidence score, alert, severity light

**Quality Assessment**:
The structured review document appended to a **Case** that records its **Findings**, **Complication Events**, overall **Clavien-Dindo Grade**, **Comprehensive Complication Index (CCI)**, **Traffic Light**, its `why` reasoning, and **Missing Information**. It starts as an unowned AI draft and becomes clinician-owned after **Clinician Sign-Off**, with the original AI draft kept for audit.
_Avoid_: Claim, prediction, report, AI result

**Case Analysis**:
The typed output of the two-stage pipeline: the extracted **Findings** plus the assembled **Complication Events** with their per-event **Clavien-Dindo Grades**.
_Avoid_: Document Analysis, extraction result, prediction

**Event Assessment**:
The decision-model verdict for one **Complication Event**: its **Clavien-Dindo Grade**, `candidate_grades`, `why` reasoning, and any **Missing Information**. The classifier sees the full chain of findings and evidence for that event.
_Avoid_: Event grade, per-event result

**Candidate Set**:
A set of plausible **Clavien-Dindo Grades** shown on a `Yellow` **Traffic Light** when a required clinical discriminator is missing or borderline. It is usually two or three grades; a single unresolved candidate is also representable. For example, `{IIIa, IIIb}` appears when anesthesia modality is undocumented.
_Avoid_: Top-k predictions, ambiguity range, options list

**Event Review**:
A clinician's decision on one open **Complication Event**: `confirmed`, `dismissed`, or `needs_information`. An event is open when its grade is unresolved, its candidate set has more than one grade, or it lists **Missing Information**. A confirmed review may carry an optional per-event **Clavien-Dindo Grade** override for audit. Reviews do not re-run event assembly, rewrite the AI draft, feed CCI, or replace the case-level grade. `dismissed` and `needs_information` require a comment.
_Avoid_: Finding review, triage, annotation

**Clinician Sign-Off**:
The explicit selection from a **Candidate Set** (`Yellow`), manual correction (`Red`), or later amendment of a **Quality Assessment**. A clinician completes it to take ownership without erasing the original AI draft or earlier sign-offs. Sign-off requires an **Event Review** for every open **Complication Event**, clears unresolved draft fields, and requires a comment when evidence is ungrounded.
_Avoid_: Override, approval, edit, save
