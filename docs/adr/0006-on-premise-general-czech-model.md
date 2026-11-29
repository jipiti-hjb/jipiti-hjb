---
status: accepted
---

# On-premise general-purpose Czech-capable model, not a medical-specialised one

We run a general-purpose open-weight multilingual model behind an OpenAI-compatible endpoint
inside the hospital network. `Qwen/Qwen3-32B` is the default for a single 80 GB GPU; a larger
mixture-of-experts model (`Qwen/Qwen3-235B-A22B` or `deepseek-ai/DeepSeek-R1-0528`) is the
choice where a multi-GPU node exists. The served id stays configuration
(`JIPITI_AGENT_MODEL`), never a clinical constant: every assessment records what produced it.

## Considered Options

- **Keep the hosted DeepSeek gateway (`deepseek-flash`)**: rejected for clinical text. The full
  Czech record leaves the hospital; `deepseek-flash` is a gateway alias rather than a
  reproducible model identity, so a provider-side model change is invisible in stored
  provenance. Compliance with the hospital's data-processing position is not ours to assume.
- **A medical-specialised open-weight model** (`Llama3-Med42-70B`, `OpenBioLLM-70B`,
  `MedGemma-27B`): rejected on evidence, not on principle. A systematic evaluation of fifteen
  open-weight LLMs on structured extraction from narrative clinical reports across six use
  cases and three languages — including Czech sarcoma pathology reports from Masaryk Memorial
  Cancer Institute — found specialised models at macro-average 0.73 versus 0.77–0.78 for
  general models, with no significant advantage for any single model. Their training is
  English-dominant, and our failure mode is Czech attribution, not medical vocabulary.
- **Tiny models (<4B)**: rejected. The same study scores the tiny group at 0.57, and Czech
  small-model benchmarks show the 0.3–4B band degrading fastest in Czech versus English.
- **Fine-tuning on our own labels**: rejected for this increment. 100 Dev and 200 Calibration
  cases cannot fit a 32B model without overfitting, and a fine-tune needs its own provenance
  and re-validation before it can replace an off-the-shelf revision.
- **One large model for both stages**: rejected. Stage 1 (attribution over the whole case) and
  stage 2 (a rubric over one chain) have different difficulty; a larger model for stage 2 only
  would be a code change, not a config change, and there is no measurement yet to justify it.

## Consequences

- Czech coverage comes from the base model's multilingual training, not from domain tuning.
  The prompt is Czech and the extraction contract requires verbatim Czech quotes, so **quote
  fidelity is the primary acceptance metric, not grade accuracy**: a model that normalises
  diacritics, "corrects" Czech orthography, or paraphrases fails `resolve_findings` and raises
  `ungrounded_evidence`. Grade accuracy is measured after, on cases that pass grounding.
- Serving is vLLM or SGLang with `--served-model-name` equal to `JIPITI_AGENT_MODEL`. Structured
  output is selected by `JIPITI_AGENT_OUTPUT`: `native` (JSON schema) for a vLLM/LiteLLM
  gateway, `prompted` for providers that reject `response_format`. The first live run against
  such a gateway failed with "System message must be at the beginning", which is why this is a
  switch rather than a constant, and why the choice is recorded in `ModelProvenance`.
- Model identity is recorded per assessment as `ModelProvenance` (model id, content-addressed
  prompt fingerprint, endpoint origin, provider) on the `Device` and as Composition extensions,
  and reconstruction from FHIR restores it.
- Provenance pins a deployment, not a model name: a gateway or local server that silently
  re-points a served id defeats it. Pin the container image digest and the weights hash in the
  deployment record.
- Selection is a measurement, not an argument: run candidates through
  `scripts/evaluate_cases.py --split BLIND` on the same ingested corpus and compare grounded
  findings, per-grade accuracy, and dangerous under-calls. No model switch is accepted without
  that run committed under `reports/`.
- This ADR makes no claim of clinical validity. Until a BLIND run exists, the model is an
  unmeasured component and the pipeline stays `Red`/`Yellow` with clinician sign-off.
