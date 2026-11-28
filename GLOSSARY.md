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
A verbatim text excerpt from a specific **Clinical Document**. It supports a **Deviation**, an **Intervention**, or the documented absence of a discriminating clinical fact.
_Avoid_: Quote, snippet, citation

**Complication Event**:
A distinct postoperative occurrence in a **Case** that pairs a **Deviation** with any resulting **Interventions**. Each occurrence carries supporting **Evidence Spans** and an individual **Clavien-Dindo Grade**.
_Avoid_: Complication, occurrence, claim, adverse event

**Clavien-Dindo Grade**:
An ordinal severity grade (`0`, `I`, `II`, `IIIa`, `IIIb`, `IVa`, `IVb`, `V`) set by the most invasive **Intervention** required for a **Complication Event**. The **Case** grade is the highest grade across all its **Complication Events**, or `0` when none occur.
_Avoid_: Score, rating, CDC

**Comprehensive Complication Index (CCI)**:
A continuous `0-100` morbidity measure for a **Case**. It combines the **Clavien-Dindo Grades** of all **Complication Events** into one cumulative score.
_Avoid_: Total grade, cumulative score

**Traffic Light**:
A three-state review indicator (`Green`, `Yellow`, `Red`) that guides a clinician to confirm, choose among candidate **Clavien-Dindo Grades**, or manually resolve a conflict or gap. It always pairs the state with explicit Czech text about the evidence instead of raw percentages.
_Avoid_: Confidence score, alert, severity light

**Quality Assessment**:
The structured review document appended to a **Case** that records its **Complication Events**, overall **Clavien-Dindo Grade**, **Comprehensive Complication Index (CCI)**, and **Traffic Light**. It starts as an unowned AI draft and becomes clinician-owned after **Clinician Sign-Off**, with the original AI draft kept for audit.
_Avoid_: Claim, prediction, report, AI result

**Candidate Set**:
A set of two or three plausible **Clavien-Dindo Grades** shown on a `Yellow` **Traffic Light** when a required clinical discriminator is missing or borderline. For example, `{IIIa, IIIb}` appears when anesthesia modality is undocumented.
_Avoid_: Top-k predictions, ambiguity range, options list

**Clinician Sign-Off**:
The explicit confirmation (`Green`), selection from a **Candidate Set** (`Yellow`), manual correction (`Red`), or later amendment of a **Quality Assessment**. A clinician completes it to take ownership without erasing the original AI draft or earlier sign-offs.
_Avoid_: Override, approval, edit, save
