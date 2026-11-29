---
status: accepted
---

# Two-stage pipeline: extraction, deterministic event assembly, per-event classification

We split the single-call decision model (ADR-0004) into two LLM stages with a deterministic
grouping step between them. Stage 1 extracts findings only; `assemble_events` groups them into
complication events; Stage 2 classifies each event's Clavien-Dindo grade independently.

## Considered Options

- **Single-call extract-and-grade (ADR-0004 as implemented)**: one prompt does both. Simple, but
  the extraction prompt anchors on grade vocabulary, and grading one cascade can bleed into
  another. On the 500-case synthetic corpus this scored 46% accuracy — below a lexical baseline
  (51.6%) — because the model conflated family-history deaths, perioperative transfusions, and
  routine ICU monitoring with complications.
- **Deterministic rule engine for grading (ADR-0002 Layer 2)**: an oracle test of the rule
  ordering on all 500 case label descriptions scored 500/500. But ADR-0004's rejection stands:
  keyword rules hard-code one hospital's phrasing and one specialty. The rules are correct on
  templates; they will not transfer.
- **Two-stage with deterministic event assembly (chosen)**: the LLM does what it is good at —
  attribution (which intervention belongs to which cascade, what is routine vs. complication,
  what is family history vs. patient) — and the deterministic step does what code is good at:
  grouping connected cascades into events without a model call. Per-event classification sees
  only one chain, so grading cannot anchor on sibling events.

## Consequences

- Stage 1 outputs `FindingsOnly`: typed findings (`deviation`, `intervention`, `context`) with
  verbatim citations and no grade. The prompt contains zero Clavien-Dindo vocabulary.
- `assemble_events` is a pure function: union-find over the findings DAG restricted to
  deviation and intervention kinds. A cascade (fistula -> abscess -> septic shock) is one event
  because its findings link through `target_finding_ids`. Independent complications are
  separate events. Context findings never create an event.
- Stage 2 outputs one `Assessment` per event: `grade`, `candidate_grades`, `why`,
  `missing_information`. The classifier receives the full chain payload including evidence
  quotes (`doc_id` + `quote` for every finding), so grading is grounded in the same citations
  the frontend displays.
- `overall_grade` is the maximum across events (CDC convention). CCI is Slankamenac arithmetic
  over per-event grades, so multi-event CCI works for the first time (e.g., IIIa + I = 27.6).
- `QualityAssessment.events` exposes the chain structure to the frontend: each event has
  `event_id`, `finding_ids`, and its own `Assessment`. On a preliminary draft each per-event
  `Assessment` is persisted as a `complication-event` Observation linked to its finding
  resources, so the verdict survives the FHIR round-trip; clinician-owned versions persist only
  the case-level grade and return no events.
- The `DocumentAnalysis` single-call schema is superseded. The `FindingsOnly` and per-event
  `Assessment` schemas and the evidence validator carry forward unchanged.
- Evidence grounding behavior is unchanged from ADR-0004: verbatim quotes resolve to offsets,
  unresolved quotes trigger `ModelRetry`, and after the retry cap the finding is kept and
  flagged as ungrounded, never silently dropped.
- Data splits follow ADR-0002: 100 Dev / 200 Calibration / 200 Blind Test, grade-stratified
  (seed 42). `scripts/evaluate_cases.py` defaults to the Blind split.
