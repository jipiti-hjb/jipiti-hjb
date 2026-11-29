# Sample cases

Ten synthetic NIS XML cases for loading a small worklist by hand. They are byte-identical to
their copies in `data/cases/`; this folder exists so an ingest run can target exactly these ten,
for example on a laptop that should not spend model calls on the full 500-case corpus.

Cases: SYN-0114, SYN-0166, SYN-0194, SYN-0225, SYN-0332, SYN-0370, SYN-0397, SYN-0444,
SYN-0448, SYN-0491.

The set covers clean grade assignments and events the model left unresolved, so the review UI
shows both the graded and the open state.

## Load the samples

With the backend running locally on port 8050 (it needs `JIPITI_AGENT_BASE` and
`JIPITI_AGENT_KEY` for assessment):

```bash
uv run python scripts/ingest_directory.py data/samples
```

With Docker Compose, the ingest service mounts this folder read-only at `/data/samples`:

```bash
docker compose --profile ingest run --rm ingest python scripts/ingest_directory.py /data/samples
```

Ingestion is idempotent: a case that already exists is skipped and clinician work is preserved.
