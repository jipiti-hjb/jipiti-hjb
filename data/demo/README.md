# Captured demo assessments

These JSON files are captured `QualityAssessment` records from the local Docker backend on
2026-11-29. They let a fresh checkout show the same worklist and event analyses without a
model call or an API key.

- `<case_id>.assessment.json` is the current assessment for that case.
- `<case_id>.draft.json` is the original AI draft for a final case, when it could be
  reconstructed from FHIR history.
- `SYN-9904.assessment.json` is the exact DeepSeek POST response, including the structural
  check and RAG precedents.

The data is synthetic. It is a capture, not a live model call, and it is not clinical
validation.

## Load the snapshots

Start the backend in demo mode with the cached set enabled:

```bash
JIPITI_DEMO_MODE=1 JIPITI_DEMO_CACHED=1 uv run python -m jipiti.api
```

`JIPITI_DEMO_ASSESSMENTS` overrides the directory, which defaults to `data/demo`.
The existing `SYN-DEMO` fixture is still seeded first. The cached loader skips
`SYN-DEMO` and any case that is already present.

## Limits

Four final cases have no `.draft.json` because their old preliminary bundles predate
per-event persistence and cannot be reconstructed: `SYN-0004`, `SYN-0010`, `SYN-9903`,
and `SYN-DEMO`. Their current final assessment is loaded, but the FHIR history has no
preliminary version.
