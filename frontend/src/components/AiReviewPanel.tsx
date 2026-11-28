import { useCallback, useEffect, useState } from 'react';
import { GovButton, GovLoading } from '@gov-design-system-ce/react';
import { fetchAiConfig, runAiReview } from '../api/client';
import type {
  AiModelReviewResultDto,
  AiReviewConfigDto,
  AiReviewResponseDto,
} from '../types/domain';

export interface AiReviewPanelProps {
  caseId: string;
  onOpenDoc: (docId: string) => void;
}

export function AiReviewPanel({ caseId, onOpenDoc }: AiReviewPanelProps) {
  const [config, setConfig] = useState<AiReviewConfigDto | null>(null);
  const [modelsInput, setModelsInput] = useState<string>('claude-3-5-sonnet, gpt-4o');
  const [includeBaseline, setIncludeBaseline] = useState<boolean>(true);
  const [reviewResult, setReviewResult] = useState<AiReviewResponseDto | null>(null);
  const [running, setRunning] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [isOpen, setIsOpen] = useState<boolean>(true);

  useEffect(() => {
    const controller = new AbortController();
    fetchAiConfig(controller.signal)
      .then((cfg) => {
        if (controller.signal.aborted) return;
        setConfig(cfg);
        if (cfg.default_models && cfg.default_models.length > 0) {
          setModelsInput(cfg.default_models.join(', '));
        }
      })
      .catch(() => {
        // Fallback silently to defaults if config endpoint is temporarily unreachable
      });

    return () => {
      controller.abort();
    };
  }, []);

  const parsedModels = modelsInput
    .split(',')
    .map((m) => m.trim())
    .filter(Boolean);

  const maxModels = config?.max_models ?? 4;
  const isOverMax = parsedModels.length > maxModels;
  const hasNoTargets = parsedModels.length === 0 && !includeBaseline;
  const canRun = !running && !isOverMax && !hasNoTargets;

  const handleRunReview = useCallback(async () => {
    if (!canRun) return;
    setRunning(true);
    setErrorMessage(null);

    try {
      const response = await runAiReview(caseId, {
        models: parsedModels,
        include_baseline: includeBaseline,
      });
      setReviewResult(response);
    } catch (err: unknown) {
      const msg =
        err instanceof Error && err.message
          ? err.message
          : 'Nepodařilo se dokončit vyhodnocení modelů. Zkontrolujte připojení.';
      setErrorMessage(msg);
    } finally {
      setRunning(false);
    }
  }, [canRun, caseId, parsedModels, includeBaseline]);

  const providerNotConfigured =
    (config && !config.configured) || (reviewResult && !reviewResult.provider_configured);

  return (
    <section className="kmr-ai-panel" aria-labelledby="kmr-ai-title" data-testid="ai-review-panel">
      <div className="kmr-ai-panel-header">
        <div className="kmr-ai-header-left">
          <span className="kmr-ai-panel-pill">Druhé čtení</span>
          <h2 id="kmr-ai-title" className="kmr-ai-title">
            Paralelní revize modelů a komparativní analýza
          </h2>
        </div>
        <button
          type="button"
          className="kmr-ai-toggle-btn"
          onClick={() => setIsOpen((prev) => !prev)}
          aria-expanded={isOpen}
        >
          {isOpen ? 'Sbalit panel' : 'Rozbalit panel'}
        </button>
      </div>

      {isOpen && (
        <div className="kmr-ai-panel-body">
          <p className="kmr-ai-lead">
            Nezávislé ověření klinických komplikací paralelními jazykovými modely vůči
            deterministickému pravidlovému jádru. Každý model vyhodnocuje text samostatně bez
            ovlivnění lékařského hodnocení.
          </p>

          {providerNotConfigured && (
            <div className="kmr-ai-alert kmr-ai-alert-warn" role="status" data-testid="provider-not-configured-guidance">
              <strong className="kmr-ai-alert-strong">Upozornění: Poskytovatel AI není nakonfigurován.</strong>
              <span className="kmr-ai-alert-text">
                {config?.note_cs ||
                  reviewResult?.note_cs ||
                  'V prostředí chybí platný API klíč pro externí modely. Baseline pravidlový engine zůstává plně funkční.'}
              </span>
            </div>
          )}

          <div className="kmr-ai-config-bar">
            <div className="kmr-ai-input-group">
              <label htmlFor="kmr-ai-models-field" className="kmr-ai-label">
                Modely k porovnání (oddělené čárkou, max. {maxModels}):
              </label>
              <input
                id="kmr-ai-models-field"
                type="text"
                className="kmr-ai-text-input"
                value={modelsInput}
                onChange={(e) => setModelsInput(e.target.value)}
                placeholder="např. claude-3-5-sonnet, gpt-4o"
                disabled={running}
              />
              {isOverMax && (
                <span className="kmr-ai-error-text" role="alert">
                  Lze zvolit nejvýše {maxModels} modely (zadáno {parsedModels.length}).
                </span>
              )}
            </div>

            <div className="kmr-ai-actions-row">
              <label className="kmr-ai-checkbox-label">
                <input
                  type="checkbox"
                  checked={includeBaseline}
                  onChange={(e) => setIncludeBaseline(e.target.checked)}
                  disabled={running}
                  className="kmr-ai-checkbox"
                />
                <span>Zahrnout deterministickou baseline</span>
              </label>

              <div className="kmr-ai-btn-wrap">
                <GovButton
                  type="solid"
                  color="primary"
                  size="m"
                  nativeType="button"
                  disabled={!canRun}
                  onClick={handleRunReview}
                >
                  {running ? 'Probíhá analýza...' : 'Spustit porovnání modelů'}
                </GovButton>
              </div>
            </div>
          </div>

          {running && (
            <div className="kmr-ai-loading-state" role="status" aria-live="polite">
              <GovLoading />
              <span className="kmr-ai-loading-text">
                Probíhá paralelní analýza dokumentů vybranými modely...
              </span>
            </div>
          )}

          {errorMessage && (
            <div className="kmr-ai-alert kmr-ai-alert-error" role="alert">
              <strong className="kmr-ai-alert-strong">Chyba:</strong> {errorMessage}
            </div>
          )}

          {reviewResult && (
            <div className="kmr-ai-results" data-testid="ai-review-results">
              <div className="kmr-ai-results-meta">
                <span>
                  Čas vygenerování:{' '}
                  <strong>{new Date(reviewResult.generated_at).toLocaleString('cs-CZ')}</strong>
                </span>
                {reviewResult.note_cs && (
                  <span className="kmr-ai-meta-note">{reviewResult.note_cs}</span>
                )}
              </div>

              <div className="kmr-ai-cards-grid">
                {reviewResult.models.map((model) => (
                  <ModelComparisonCard
                    key={model.model}
                    modelResult={model}
                    onOpenDoc={onOpenDoc}
                  />
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </section>
  );
}

interface ModelComparisonCardProps {
  modelResult: AiModelReviewResultDto;
  onOpenDoc: (docId: string) => void;
}

function ModelComparisonCard({ modelResult, onOpenDoc }: ModelComparisonCardProps) {
  const isBaseline =
    modelResult.source === 'baseline' || modelResult.model === 'deterministic-rule-engine';

  return (
    <article
      className={`kmr-ai-model-card ${isBaseline ? 'kmr-ai-card-baseline' : ''}`}
      data-testid={`model-card-${modelResult.model}`}
    >
      <div className="kmr-ai-card-top">
        <div className="kmr-ai-card-title-line">
          <h3 className="kmr-ai-card-title">
            {isBaseline ? 'Deterministická pravidla (Baseline)' : modelResult.model}
          </h3>
          <div className="kmr-ai-card-badges">
            <span className={`kmr-ai-source-badge ${isBaseline ? 'baseline' : 'llm'}`}>
              {isBaseline ? 'Baseline' : modelResult.source}
            </span>
            {modelResult.error ? (
              <span className="kmr-ai-status-badge error">Chyba</span>
            ) : (
              <span className="kmr-ai-status-badge success">Ověřeno</span>
            )}
          </div>
        </div>

        {modelResult.summary_cs && (
          <p className="kmr-ai-card-summary">{modelResult.summary_cs}</p>
        )}
      </div>

      <div className="kmr-ai-metrics-grid">
        <div className="kmr-ai-metric-item">
          <span className="kmr-ai-metric-name">Počet nálezů</span>
          <span className="kmr-ai-metric-value">{modelResult.findings.length}</span>
        </div>
        <div className="kmr-ai-metric-item">
          <span className="kmr-ai-metric-name">Doba zpracování</span>
          <span className="kmr-ai-metric-value">
            {modelResult.duration_ms < 1000
              ? `${modelResult.duration_ms} ms`
              : `${(modelResult.duration_ms / 1000).toFixed(2)} s`}
          </span>
        </div>
        <div className="kmr-ai-metric-item">
          <span className="kmr-ai-metric-name">Odmítnuté halucinace</span>
          <span className="kmr-ai-metric-value">{modelResult.rejected_ungrounded}</span>
        </div>
        <div className="kmr-ai-metric-item">
          <span className="kmr-ai-metric-name">Spárované události</span>
          <span className="kmr-ai-metric-value">
            {modelResult.matched_event_ids?.length ?? 0}
          </span>
        </div>
      </div>

      {modelResult.error && (
        <div className="kmr-ai-model-error-banner" role="alert" data-testid={`model-error-${modelResult.model}`}>
          <strong className="kmr-ai-error-label">Chyba modelu:</strong> {modelResult.error}
        </div>
      )}

      <div className="kmr-ai-findings-container">
        <h4 className="kmr-ai-findings-title">
          Detekované nálezy ({modelResult.findings.length})
        </h4>

        {modelResult.findings.length === 0 && !modelResult.error && (
          <div className="kmr-ai-no-findings">Žádné komplikace nebyly tímto modelem detekovány.</div>
        )}

        <div className="kmr-ai-findings-list">
          {modelResult.findings.map((f) => (
            <div
              key={f.finding_id}
              className="kmr-ai-finding-item"
              data-testid={`finding-${f.finding_id}`}
              onClick={() => onOpenDoc(f.doc_id)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                  e.preventDefault();
                  onOpenDoc(f.doc_id);
                }
              }}
            >
              <div className="kmr-ai-finding-row-head">
                <span className="kmr-ai-finding-label">{f.label}</span>
                <div className="kmr-ai-finding-tags">
                  <span className="kmr-ai-finding-grade">
                    {f.proposed_grade ? `Stupeň CD: ${f.proposed_grade}` : 'Bez stupně'}
                  </span>
                  <span className="kmr-ai-finding-conf">
                    Jistota: {Math.round(f.confidence * 100)} %
                  </span>
                  <span
                    className={`kmr-ai-finding-grounded ${f.grounded ? 'grounded-ok' : 'grounded-warn'}`}
                  >
                    {f.grounded ? 'Podloženo textem' : 'Nepodloženo'}
                  </span>
                </div>
              </div>

              <blockquote className="kmr-ai-finding-quote">
                „{f.quote}“
              </blockquote>

              <div className="kmr-ai-finding-rationale">
                <strong className="kmr-ai-dim-text">Odůvodnění:</strong> {f.rationale_cs}
              </div>

              <div className="kmr-ai-finding-footer">
                <button
                  type="button"
                  className="kmr-ai-doc-jump-btn"
                  onClick={(e) => {
                    e.stopPropagation();
                    onOpenDoc(f.doc_id);
                  }}
                  data-testid={`jump-btn-${f.finding_id}`}
                >
                  Přejít na dokument {f.doc_id} (Den {f.day_offset >= 0 ? `+${f.day_offset}` : f.day_offset}) →
                </button>

                {f.matched_event_id && (
                  <span className="kmr-ai-matched-tag">
                    Událost: <code>{f.matched_event_id}</code>
                  </span>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </article>
  );
}
