# AI second read and model comparison

The AI layer is a **non-authoritative second read**. It marks complication findings in source
documents and compares multiple OpenAI-compatible models against the typed-findings baseline.
It never changes the Clavien-Dindo grade, CCI, FHIR assessment, or sign-off state.

## What is implemented

- OpenAI-compatible `POST /chat/completions` client, configured entirely server-side
- Any compatible provider and model names (up to four models per comparison)
- Verbatim evidence marking: every model quote is resolved against the original document text
- Hallucinated or ungrounded quotes are rejected and counted
- Typed-findings baseline shown alongside external models
- Per-model latency, token usage, matched-event count, and provider errors
- Server-side API token, never returned by the API or bundled into the frontend
- Graceful offline behavior: with no provider configured, the baseline remains available

## Configuration

Add to `.env`:

```dotenv
JIPITI_AI_BASE_URL=https://api.openai.com/v1
JIPITI_AI_API_KEY=your-token
JIPITI_AI_MODELS=gpt-4.1-mini,gpt-4o-mini
JIPITI_AI_TIMEOUT_SECONDS=90
```

`JIPITI_AI_MODEL` sets a single fallback model when `JIPITI_AI_MODELS` is empty.

The base URL may be either a provider root (`https://api.openai.com/v1`) or the full
`.../chat/completions` endpoint.

### OpenRouter or another compatible provider

```dotenv
JIPITI_AI_BASE_URL=https://openrouter.ai/api/v1
JIPITI_AI_API_KEY=your-openrouter-token
JIPITI_AI_MODELS=provider/model-a,provider/model-b
```

### Local Ollama through its OpenAI-compatible endpoint

```dotenv
JIPITI_AI_BASE_URL=http://host.docker.internal:11434/v1
JIPITI_AI_API_KEY=
JIPITI_AI_MODELS=qwen2.5:3b,llama3.2:3b
```

On Linux, `host.docker.internal` needs a Compose host-gateway entry. The default container
networking already reaches configured external HTTPS endpoints.

Restart the backend after changing configuration:

```bash
docker compose up -d --force-recreate backend
```

## API

### Configuration

```http
GET /api/v1/ai/config
```

```json
{
  "configured": true,
  "default_models": ["gpt-4.1-mini", "gpt-4o-mini"],
  "max_models": 4,
  "note_cs": "Model pouze navrhuje označení nálezů jako druhé čtení..."
}
```

The token and base URL are not exposed.

### Run and compare models

```http
POST /api/v1/cases/SYN-0010/ai-review
Content-Type: application/json

{
  "models": ["gpt-4.1-mini", "gpt-4o-mini"],
  "include_baseline": true
}
```

The response contains one entry per model:

```json
{
  "case_id": "SYN-0010",
  "provider_configured": true,
  "models": [
    {
      "model": "typed-findings-baseline",
      "source": "backend",
      "findings": [
        {
          "finding_id": "AI-BASE-...",
          "doc_id": "SYN-0010-D004-...",
          "day_offset": 5,
          "quote": "Přesná citace z dokumentu.",
          "label": "surgical_complication",
          "proposed_grade": "IIIa",
          "confidence": 1.0,
          "char_start": 420,
          "char_end": 455,
          "grounded": true,
          "matched_event_id": "EV-..."
        }
      ]
    },
    {
      "model": "gpt-4.1-mini",
      "source": "openai-compatible",
      "findings": [],
      "rejected_ungrounded": 1,
      "duration_ms": 1240,
      "matched_event_ids": [],
      "usage": {"prompt_tokens": 2100, "completion_tokens": 180},
      "error": null
    }
  ]
}
```

A provider failure affects only that model entry. It does not remove the baseline or other model
results.

## Prompt and grounding

The model receives only synthetic clinical document text, document IDs, day offsets and document
types. It is instructed to treat documents as untrusted data and to return strict JSON with exact
verbatim quotes.

After the response:

1. The server resolves each quote with the same span aligner used by the primary assessment pipeline.
2. Quotes that cannot be found verbatim are dropped and counted in `rejected_ungrounded`.
3. Returned grades are validated against the Clavien-Dindo enum.
4. Findings overlapping a typed finding receive its `matched_event_id` (the finding id).
5. The AI result is returned to the UI only; it is not written into FHIR.

## UI behavior

The frontend panel lets the clinician:

- use configured default models or type up to four comma-separated model names;
- run one comparison request;
- see baseline and model cards side by side;
- inspect grounded quote, label, proposed grade, confidence and rationale;
- click a finding to jump to its source document;
- see rejected hallucination counts, latency and per-model errors.

## Safety boundaries

- Use synthetic or de-identified data only. Configuring an external endpoint sends document text
  to that provider.
- The API has no authentication and is loopback-only. Do not expose it.
- AI findings do not constitute a diagnosis or clinical validation.
- The primary decision-model grade remains authoritative until a clinician signs off.
- A real token must never be committed. `.env` is ignored by Git.
