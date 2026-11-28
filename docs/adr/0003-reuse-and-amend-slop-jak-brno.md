---
status: proposed
---

# Proposed ADR-0003: Reuse-and-amend plan against `slop-jak-brno` (hackjakbrno) before implementation starts

This is a planning-stage review submitted **before any implementation work begins** in
`jipiti-hjb`, based on a deep, file-level comparison against an existing working
hackathon implementation of the same problem (`slop-jak-brno` / "hackjakbrno" — Clavien-Dindo
grading from Czech surgical NIS XML, IRIS FHIR R4 persistence, HITL clinician review).
That system is fully running (Docker Compose, FastAPI backend, Next.js cockpit, IRIS FHIR
+ SQL), has 68 unit + 216 E2E tests passing, and has already been through a security/clinical/
commercialization review. It therefore gives concrete, executed evidence for several claims this
ADR set needs, not just design intent.

## 1. What should be reused as-is

**`slop-jak-brno`'s XML→FHIR ingestion adapter is already explicitly credited** in
ADR-0001 ("built on the parser fixes from `slop-jak-brno`"). Concretely, keep:

- The Czech NIS XML parsing logic for `OPE.Protokol`, `INP.Epikriza`, `INP.PrijmaciZprava`,
  `INP.ZaverecnaZprava`, `RIS.Nalez`, `LAB.Metoda`, `RCP.Lek` document types and their
  day/hour-offset normalization (`fhir_mapper.py` / `xml_parser.py` in that repo).
- The `Patient` / `Encounter` / `Procedure` / `DocumentReference` resource builders —
  deterministic ids (`sha1`-derived), PUT-based idempotent transaction bundles, and the
  `fhir_datetime()` de-identified anchor-offset mapping. These are generic, uncontroversial,
  and already battle-tested against 500 synthetic cases with 0 duplicate/missing Patient ids
  in a live IRIS instance.
- The **local zero-egress embedding stack**: `intfloat/multilingual-e5-small`, 384-dim,
  ONNX runtime, `HF_HUB_OFFLINE=1`. If this ADR set's DSPy/Pydantic-AI layer needs embeddings
  for the dual-pass agreement feature or for retrieval, reuse this model/approach rather than
  re-selecting one — it is already proven offline-safe, which matters a lot for a hospital
  pilot (see §3a).
- The **HNSW vector-similarity "similar cases" feature**: `Clinical.CohortVectorStore` /
  `Clinical.DocVectorStore` with `VECTOR_COSINE` + `HNSW(Distance='Cosine', M=16,
  efConstruction=200)` IRIS indexes, exposed as a clinician-facing "5 similar cases in cohort"
  panel. Nothing in the current ADR set covers this, and it was one of the more positively
  received clinician-facing features in review. Worth an explicit ADR line on whether it's
  in scope, and if so, built on IRIS FHIR SQL Builder projections (see §2) rather than a
  parallel `Clinical.CohortVectorStore`.

## 2. What ADR-0001 already correctly rejects — confirmed from direct evidence, not just intent

ADR-0001 rejects "Parallel custom `Clinical.*` SQL tables beside FHIR" as an option. This
is not a hypothetical failure mode — **it is exactly what `slop-jak-brno` shipped**
(`backend/app/db/schema.py`): `Clinical.Episode`, `Clinical.DailySnapshot`,
`Clinical.ComplicationEvent`, `Clinical.HitlAudit`, `Clinical.DocVectorStore`,
`Clinical.CohortVectorStore`, `Clinical.HitlExemplarStore` — seven custom tables running
fully in parallel with the FHIR bundle written to `/fhir/r4`. Confirmed consequence in that
codebase: FHIR and SQL drift out of sync (one live case showed 22 `Observation` resources in
the mapper output vs. 21 persisted/read back from IRIS FHIR — a dropped resource with no
alerting). ADR-0001's rejection is correct; this ADR explicitly affirms it and recommends the
same red flag be tested for in `jipiti-hjb`'s own CI (a "mapper output count == FHIR SQL
Builder projected count" smoke test per resource type).

ADR-0001 also rejects `AdverseEvent`-with-overwrite "as in `slop-jak-brno`" — also confirmed:
that repo's `build_primary_adverse_event()` emits one `AdverseEvent` per episode
(`{episode}-ae-primary`) that is overwritten in place on every HITL correction via a PUT
transaction entry, with no FHIR `_history`/`Provenance` trail distinguishing the AI draft from
the clinician-corrected value, and no representation for grade `0`. The `Composition` +
`Observation` + `Provenance` + FHIR `_history`/`relatesTo: replaces` model in ADR-0001 is a
real improvement and should proceed as planned.

## 3. Where this ADR set should be pushed back on / hardened before implementation starts

### 3a. Zero-egress must be stated explicitly for DSPy and Pydantic-AI, not implied

ADR-0002 says "DSPy tunes instructions offline on the 100-case Dev split." That's fine if
"offline" also means **no call to a hosted LLM API with real (even synthetic-PII-shaped)
clinical text**. `slop-jak-brno`'s review found this exact risk area already: its own project
treats zero-egress as a hard requirement (`HF_HUB_OFFLINE`, a frontend URL-scrubber script to
catch accidental external calls, local ONNX models only) specifically because hospital pilot
procurement in CZ/NIS2/GDPR contexts gates on it. Before implementation starts, ADR-0002
should state explicitly:
- which model(s) DSPy/Pydantic-AI call at each of the four layers,
- whether any of them are hosted/remote APIs (OpenAI, Anthropic, etc.) even just for the
  offline Dev-split tuning step, and
- if so, an explicit decision on whether synthetic-only data is acceptable there or whether a
  fully local model (ties back to §1 — reuse the existing local-model precedent) is required
  for *all* layers, not only inference.

### 3b. The 100/200/200 split needs a stated leakage-prevention process, or it will repeat a
   known failure mode

`slop-jak-brno` shipped a dedicated `scripts/check_leakage.py` gate specifically because an
earlier iteration had TEST-split episode references leaking into training artifacts. ADR-0002
proposes Dev/Calibration/Blind-Test splits plus **DSPy tuning + a deterministic rule engine +
a calibrated model**, which is more moving parts, not fewer. Recommend this ADR explicitly
commits to an automated CI gate (not just split discipline by convention) that fails the build
if any Blind-Test episode id appears in a DSPy few-shot example, a rule-engine fixture, or the
conformal-prediction fit data. This should be called out as a consequence, not left implicit.

### 3c. IRIS FHIR HTTP-only ("avoid the 8-connection DB-API limit") needs a load number, not just
   a policy

ADR-0001 commits to using only `/fhir/r4` HTTP for all reads/writes specifically to avoid
Community Edition's DB-API connection cap. `slop-jak-brno` found this same constraint and
worked around it by using the DB-API for internal `Clinical.*` tables and FHIR HTTP for the
canonical record — a split that worked but is exactly the dual-store pattern ADR-0001
correctly rejects. If `jipiti-hjb` is now FHIR-HTTP-only everywhere, including for the Layer-1
dual-pass extractor's intermediate reads/writes, this ADR should state an expected
requests-per-case figure (dual-pass means roughly double the FHIR read volume vs. a
single-pass pipeline) and confirm it was load-tested against IRIS Community Edition's HTTP
gateway before committing, not just the DB-API connection count. This is a real risk the prior
project did not have to solve (it mitigated by *not* doing FHIR-only), so there's no existing
evidence this holds up at the proposed case volume.

### 3d. Conformal-triage conservativeness could make throughput worse than the baseline it is
   meant to beat

ADR-0002 forces `IVa`/`IVb`/`V` to `Red` unless Pass A and Pass B unanimously agree, all quotes
align, and the deterministic safety net agrees. That is clinically the right default for the
most severe grades, but no success/failure criterion is stated for *how many* cases should
realistically land `Red` given real document quality. `slop-jak-brno`'s commercialization
review flagged this exact risk from the other direction: a triage tool that routes too much to
manual review loses its ROI case with hospital quality departments (the pitch is reduced
clinician review time). Recommend this ADR add an explicit target range (e.g., "<X% of Blind
Test cases Red for grades ≥ IIIa") as an acceptance criterion for the Calibration split fit,
so "safe by default" doesn't silently become "automates nothing."

### 3e. Clinician switcher is explicitly a hackathon-only decision — make the pilot-readiness
   gap and plan explicit now

ADR-0001 already flags this as a demo-only shortcut ("instead of full login or OAuth"). Good —
but `slop-jak-brno`'s own security review (flagging zero auth/authz on its FastAPI/FastMCP
layer, hardcoded IRIS admin credentials, and 0.0.0.0 binding with no TLS) shows how easily a
"demo-only" auth shortcut survives unaddressed all the way to a "should we sell this" review.
Recommend this ADR commit to a specific pre-pilot auth design (even just "SMART-on-FHIR +
Practitioner-scoped OAuth, tracked as follow-up ADR-000X") now, rather than leaving it as an
undated TODO, given it's the single most-cited blocker found against the sibling project.

## 4. Net recommendation

Proceed with ADR-0001/0002 as the architecture baseline — the FHIR-native, no-shadow-table,
immutable-audit-trail, calibrated-triage design is a real improvement over `slop-jak-brno`'s
shipped implementation, confirmed point-by-point against that running system rather than
assumed. Before implementation starts, add the five amendments above (zero-egress scoping,
automated leakage CI gate, FHIR HTTP load test target, Red-rate acceptance criterion, dated
auth follow-up) as explicit consequences, and reuse the XML parsing adapter, local embedding
model, and HNSW similar-case search from `slop-jak-brno` rather than re-deriving them.
