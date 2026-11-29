import type { Finding } from '../api/types';
import { formatDayOffsetsWithDates, type DateAnchor } from '../domain/dates';
import { isEvidenceSpanGrounded } from '../domain/evidence';
import { kindLabel } from '../domain/labels';
import {
  isReviewComplete,
  reviewedYellowCount,
  unresolvedYellowFindings,
  yellowFindings,
  type ReviewDraft,
} from '../domain/review';

type CardState = 'open' | 'clear' | 'confirmed' | 'dismissed' | 'needs_information';

function cardState(finding: Finding, draft: ReviewDraft | undefined): CardState {
  if (draft?.decision) {
    if (!isReviewComplete(draft)) return 'open';
    return draft.decision;
  }
  return finding.triage === 'green' ? 'clear' : 'open';
}

function stateLabel(state: CardState, finding: Finding): string {
  if (state === 'clear') return 'Jisté';
  if (state === 'confirmed') return 'Potvrzeno';
  if (state === 'dismissed') return 'Zamítnuto';
  if (state === 'needs_information') return 'Nelze rozhodnout';
  return finding.triage === 'green' ? 'Jisté' : 'K rozhodnutí';
}

function missingLabel(count: number): string {
  if (count === 1) return 'Chybí 1 údaj';
  if (count >= 2 && count <= 4) return `Chybí ${count} údaje`;
  return `Chybí ${count} údajů`;
}

interface FindingRailProps {
  findings: readonly Finding[];
  anchor: DateAnchor | null;
  reviews: Record<string, ReviewDraft>;
  activeFindingId: string | null;
  owned: boolean;
  missingInformation: readonly string[];
  onSelectFinding: (findingId: string) => void;
  onToggleFinding: (findingId: string) => void;
  onChangeDraft: (findingId: string, draft: ReviewDraft) => void;
  onCommit: (findingId: string, draft: ReviewDraft) => void;
  onSignOff: () => void;
}

export function FindingRail({
  findings,
  anchor,
  reviews,
  activeFindingId,
  owned,
  missingInformation,
  onSelectFinding,
  onToggleFinding,
  onChangeDraft,
  onCommit,
  onSignOff,
}: FindingRailProps) {
  const yellow = yellowFindings(findings);
  const reviewed = reviewedYellowCount(findings, reviews);
  const unresolved = unresolvedYellowFindings(findings, reviews);
  const progress = yellow.length > 0 ? (reviewed / yellow.length) * 100 : 0;

  function renderFindingCard(finding: Finding) {
    return (
      <FindingCard
        key={finding.finding_id}
        finding={finding}
        anchor={anchor}
        draft={reviews[finding.finding_id]}
        active={finding.finding_id === activeFindingId}
        onSelectFinding={onSelectFinding}
        onToggleFinding={onToggleFinding}
        onChangeDraft={onChangeDraft}
        onCommit={onCommit}
      />
    );
  }

  return (
    <aside id="findings-rail" className="findings-rail" aria-labelledby="findings-rail-title">
      <div className="findings-rail__head">
        <div className="findings-rail__head-row">
          <h2 id="findings-rail-title" className="findings-rail__title">
            Zjištění
          </h2>
          {yellow.length > 0 ? (
            <p className="findings-rail__count">
              {reviewed} ze {yellow.length}
            </p>
          ) : null}
        </div>
        {yellow.length > 0 ? (
          <div
            className="findings-progress"
            role="progressbar"
            aria-label="Rozhodnutá zjištění"
            aria-valuemin={0}
            aria-valuemax={yellow.length}
            aria-valuenow={reviewed}
          >
            <span className="findings-progress__bar" style={{ width: `${progress}%` }} />
          </div>
        ) : null}
      </div>

      <div className="findings-rail__list">
        {findings.length === 0 ? (
          <p className="findings-rail__empty">Žádná zjištění.</p>
        ) : null}
        {findings.map(renderFindingCard)}

        {missingInformation.length > 0 ? (
          <details className="missing-info">
            <summary>
              <span className="missing-info__icon" aria-hidden="true">
                <svg viewBox="0 0 16 16" width="16" height="16">
                  <path
                    d="M8 1.8 14.2 13.2H1.8L8 1.8Z"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.4"
                    strokeLinejoin="round"
                  />
                  <path
                    d="M8 6v3.2"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.4"
                    strokeLinecap="round"
                  />
                  <circle cx="8" cy="11.4" r="0.8" fill="currentColor" />
                </svg>
              </span>
              <span>{missingLabel(missingInformation.length)}</span>
              <Chevron className="missing-info__chevron" />
            </summary>
            <ul>
              {missingInformation.map((item) => (
                <li key={item}>{formatDayOffsetsWithDates(item, anchor)}</li>
              ))}
            </ul>
          </details>
        ) : null}
      </div>

      <div className="findings-rail__foot">
        <button
          type="button"
          className="button findings-rail__submit"
          disabled={!owned && unresolved.length > 0}
          onClick={onSignOff}
        >
          {owned ? 'Upravit klasifikaci' : 'Převzít klasifikaci'}
        </button>
      </div>
    </aside>
  );
}

function FindingCard({
  finding,
  anchor,
  draft,
  active,
  onSelectFinding,
  onToggleFinding,
  onChangeDraft,
  onCommit,
}: {
  finding: Finding;
  anchor: DateAnchor | null;
  draft: ReviewDraft | undefined;
  active: boolean;
  onSelectFinding: (findingId: string) => void;
  onToggleFinding: (findingId: string) => void;
  onChangeDraft: (findingId: string, draft: ReviewDraft) => void;
  onCommit: (findingId: string, draft: ReviewDraft) => void;
}) {
  const state = cardState(finding, draft);
  const current = draft ?? { comment: '' };
  const showActions = finding.triage === 'yellow' || current.decision !== undefined;
  const needsReason =
    current.decision === 'dismissed' || current.decision === 'needs_information';
  const ungrounded = finding.evidence.some((span) => !isEvidenceSpanGrounded(span));

  function update(update: Partial<ReviewDraft>) {
    onChangeDraft(finding.finding_id, { ...current, ...update });
  }

  return (
    <article
      id={`finding-card-${finding.finding_id}`}
      className={`finding-card${active ? ' finding-card--active' : ''}`}
      data-state={state}
      aria-labelledby={`finding-title-${finding.finding_id}`}
    >
      <button
        type="button"
        className="finding-card__summary"
        aria-expanded={active}
        aria-controls={`finding-body-${finding.finding_id}`}
        onClick={() => {
          if (window.getSelection()?.toString().trim()) return;
          if (active) onToggleFinding(finding.finding_id);
          else onSelectFinding(finding.finding_id);
        }}
      >
        <span className="finding-card__meta">{kindLabel(finding.kind)}</span>
        <span className="finding-card__side">
          <span className="finding-card__state">{stateLabel(state, finding)}</span>
          <Chevron className={`finding-card__chevron${active ? ' is-open' : ''}`} />
        </span>
        <span
          id={`finding-title-${finding.finding_id}`}
          className="finding-card__content"
        >
          {formatDayOffsetsWithDates(finding.content, anchor)}
        </span>
      </button>

      <div
        id={`finding-body-${finding.finding_id}`}
        className="finding-card__body"
        hidden={!active}
      >
          {ungrounded ? (
            <p className="finding-card__warning">
              Citaci se v dokumentu nepodařilo ověřit.
            </p>
          ) : null}

        {finding.why ? (
          <details className="finding-card__why">
            <summary className="finding-card__why-summary">
              <span className="finding-card__why-icon" aria-hidden="true">
                <svg viewBox="0 0 16 16" width="16" height="16">
                  <circle
                    cx="8"
                    cy="8"
                    r="6.5"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.4"
                  />
                  <path
                    d="M8 7.2v4"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.4"
                    strokeLinecap="round"
                  />
                  <circle cx="8" cy="4.9" r="0.8" fill="currentColor" />
                </svg>
              </span>
              <span>Proč</span>
              <Chevron className="finding-card__why-chevron" />
            </summary>
            <p className="finding-card__why-text">
              {formatDayOffsetsWithDates(finding.why, anchor)}
            </p>
          </details>
        ) : null}

        {showActions ? (
          <div className="finding-card__actions">
            <button
              type="button"
              className="button"
              onClick={() =>
                onCommit(finding.finding_id, {
                  decision: 'confirmed',
                  comment: current.comment,
                })
              }
            >
              Potvrdit
            </button>
            <div className="finding-card__action-row">
              <button
                type="button"
                className={`button button--ghost${
                  current.decision === 'dismissed' ? ' is-selected' : ''
                }`}
                aria-pressed={current.decision === 'dismissed'}
                onClick={() => update({ decision: 'dismissed' })}
              >
                Zamítnout
              </button>
              <button
                type="button"
                className={`button button--ghost${
                  current.decision === 'needs_information' ? ' is-selected' : ''
                }`}
                aria-pressed={current.decision === 'needs_information'}
                onClick={() => update({ decision: 'needs_information' })}
              >
                Nelze rozhodnout
              </button>
            </div>

            {needsReason ? (
              <div className="field finding-card__reason">
                <label htmlFor={`reason-${finding.finding_id}`}>Důvod</label>
                <textarea
                  id={`reason-${finding.finding_id}`}
                  rows={3}
                  value={current.comment}
                  aria-required="true"
                  onChange={(event) => update({ comment: event.target.value })}
                />
                <button
                  type="button"
                  className="button"
                  disabled={!isReviewComplete(current)}
                  onClick={() => onCommit(finding.finding_id, current)}
                >
                  Pokračovat
                </button>
              </div>
            ) : null}
          </div>
        ) : null}

      </div>
    </article>
  );
}

function Chevron({ className }: { className?: string }) {
  return (
    <svg
      className={className}
      viewBox="0 0 16 16"
      width="16"
      height="16"
      aria-hidden="true"
    >
      <path
        d="M4 6l4 4 4-4"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
