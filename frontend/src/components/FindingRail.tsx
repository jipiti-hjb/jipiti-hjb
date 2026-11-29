import { formatDayOffsetsWithDates, type DateAnchor } from '../domain/dates';
import { isEvidenceSpanGrounded } from '../domain/evidence';
import { gradeLabel, kindLabel } from '../domain/labels';
import {
  eventNeedsReview,
  isReviewComplete,
  openEvents,
  reviewedEventCount,
  reviewState,
  unresolvedEvents,
  type ReviewDraft,
  type ReviewEvent,
  type ReviewState,
} from '../domain/review';

function stateLabel(state: ReviewState): string {
  if (state === 'clear') return 'Jisté';
  if (state === 'confirmed') return 'Potvrzeno';
  if (state === 'dismissed') return 'Zamítnuto';
  if (state === 'needs_information') return 'Nelze rozhodnout';
  if (state === 'owned') return 'Převzato';
  return 'K rozhodnutí';
}

function missingLabel(count: number): string {
  if (count === 1) return 'Chybí 1 údaj';
  if (count >= 2 && count <= 4) return `Chybí ${count} údaje`;
  return `Chybí ${count} údajů`;
}

function findingCountLabel(count: number): string {
  if (count === 1) return '1 zjištění';
  if (count >= 2 && count <= 4) return `${count} zjištění`;
  return `${count} zjištění`;
}

interface FindingRailProps {
  events: readonly ReviewEvent[];
  anchor: DateAnchor | null;
  reviews: Record<string, ReviewDraft>;
  activeEventId: string | null;
  owned: boolean;
  onSelectEvent: (eventId: string) => void;
  onToggleEvent: (eventId: string) => void;
  onSelectFinding: (findingId: string) => void;
  onChangeDraft: (eventId: string, draft: ReviewDraft) => void;
  onCommit: (eventId: string, draft: ReviewDraft) => void;
  onSignOff: () => void;
}

export function FindingRail({
  events,
  anchor,
  reviews,
  activeEventId,
  owned,
  onSelectEvent,
  onToggleEvent,
  onSelectFinding,
  onChangeDraft,
  onCommit,
  onSignOff,
}: FindingRailProps) {
  const open = openEvents(events);
  const reviewed = reviewedEventCount(events, reviews);
  const unresolved = unresolvedEvents(events, reviews);
  const progress = open.length > 0 ? (reviewed / open.length) * 100 : 0;

  return (
    <aside id="findings-rail" className="findings-rail" aria-labelledby="findings-rail-title">
      <div className="findings-rail__head">
        <div className="findings-rail__head-row">
          <h2 id="findings-rail-title" className="findings-rail__title">
            Návrhy
          </h2>
          {open.length > 0 ? (
            <p className="findings-rail__count">
              {reviewed} ze {open.length}
            </p>
          ) : null}
        </div>
        {open.length > 0 ? (
          <div
            className="findings-progress"
            role="progressbar"
            aria-label="Rozhodnuté události"
            aria-valuemin={0}
            aria-valuemax={open.length}
            aria-valuenow={reviewed}
          >
            <span className="findings-progress__bar" style={{ width: `${progress}%` }} />
          </div>
        ) : null}
      </div>

      <div className="findings-rail__list">
        {events.length === 0 ? <p className="findings-rail__empty">Žádné události.</p> : null}
        {events.map((event) => (
          <EventCard
            key={event.event_id}
            event={event}
            anchor={anchor}
            draft={reviews[event.event_id]}
            active={event.event_id === activeEventId}
            onSelectEvent={onSelectEvent}
            onToggleEvent={onToggleEvent}
            onSelectFinding={onSelectFinding}
            onChangeDraft={onChangeDraft}
            onCommit={onCommit}
          />
        ))}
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

function EventCard({
  event,
  anchor,
  draft,
  active,
  onSelectEvent,
  onToggleEvent,
  onSelectFinding,
  onChangeDraft,
  onCommit,
}: {
  event: ReviewEvent;
  anchor: DateAnchor | null;
  draft: ReviewDraft | undefined;
  active: boolean;
  onSelectEvent: (eventId: string) => void;
  onToggleEvent: (eventId: string) => void;
  onSelectFinding: (findingId: string) => void;
  onChangeDraft: (eventId: string, draft: ReviewDraft) => void;
  onCommit: (eventId: string, draft: ReviewDraft) => void;
}) {
  const state = reviewState(event, draft);
  const current = draft ?? { comment: '' };
  const assessment = event.assessment;
  const needsReason =
    current.decision === 'dismissed' || current.decision === 'needs_information';
  const showActions = assessment !== null && (eventNeedsReview(event) || current.decision !== undefined);
  const ungrounded = event.findings.some((finding) =>
    finding.evidence.some((span) => !isEvidenceSpanGrounded(span)),
  );
  const primary = event.findings[0];
  const candidates = assessment?.candidate_grades ?? [];
  const missing = assessment?.missing_information ?? [];

  function update(update: Partial<ReviewDraft>) {
    onChangeDraft(event.event_id, { ...current, ...update });
  }

  return (
    <article
      id={`finding-card-${event.event_id}`}
      className={`finding-card${active ? ' finding-card--active' : ''}`}
      data-state={state}
      aria-labelledby={`finding-title-${event.event_id}`}
    >
      <button
        type="button"
        className="finding-card__summary"
        aria-expanded={active}
        aria-controls={`finding-body-${event.event_id}`}
        onClick={() => {
          if (window.getSelection()?.toString().trim()) return;
          if (active) onToggleEvent(event.event_id);
          else onSelectEvent(event.event_id);
        }}
      >
        <span className="finding-card__meta">
          Událost {event.event_id} · {findingCountLabel(event.findings.length)}
        </span>
        <span className="finding-card__side">
          <span className="finding-card__state">{stateLabel(state)}</span>
          <Chevron className={`finding-card__chevron${active ? ' is-open' : ''}`} />
        </span>
        <span id={`finding-title-${event.event_id}`} className="finding-card__content">
          {primary ? formatDayOffsetsWithDates(primary.content, anchor) : 'Událost'}
        </span>
      </button>

      <div id={`finding-body-${event.event_id}`} className="finding-card__body" hidden={!active}>
        {assessment ? (
          <p className="event-card__grade">
            <span>Návrh</span>
            <strong>{gradeLabel(assessment.grade)}</strong>
            {candidates.length > 1 ? (
              <span className="event-card__candidates">{candidates.join(' / ')}</span>
            ) : null}
          </p>
        ) : (
          <p className="event-card__grade">
            <span>Stav</span>
            <strong>Převzato lékařem</strong>
          </p>
        )}

        {assessment?.why ? (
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
              {formatDayOffsetsWithDates(assessment.why, anchor)}
            </p>
          </details>
        ) : null}

        {event.findings.length > 0 ? (
          <div className="finding-card__findings">
            <p className="finding-card__section-label">Zjištění v události</p>
            {event.findings.map((finding) => (
              <button
                key={finding.finding_id}
                type="button"
                className="finding-card__finding"
                onClick={() => onSelectFinding(finding.finding_id)}
              >
                <span className="finding-card__finding-kind">{kindLabel(finding.kind)}</span>
                <span>{formatDayOffsetsWithDates(finding.content, anchor)}</span>
              </button>
            ))}
          </div>
        ) : null}

        {ungrounded ? (
          <p className="finding-card__warning">Citaci se v dokumentu nepodařilo ověřit.</p>
        ) : null}

        {missing.length > 0 ? (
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
              <span>{missingLabel(missing.length)}</span>
              <Chevron className="missing-info__chevron" />
            </summary>
            <ul>
              {missing.map((item) => (
                <li key={item}>{formatDayOffsetsWithDates(item, anchor)}</li>
              ))}
            </ul>
          </details>
        ) : null}

        {showActions ? (
          <div className="finding-card__actions">
            <button
              type="button"
              className="button"
              onClick={() =>
                onCommit(event.event_id, {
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
                <label htmlFor={`reason-${event.event_id}`}>Důvod</label>
                <textarea
                  id={`reason-${event.event_id}`}
                  rows={3}
                  value={current.comment}
                  aria-required="true"
                  onChange={(event) => update({ comment: event.target.value })}
                />
                <button
                  type="button"
                  className="button"
                  disabled={!isReviewComplete(current)}
                  onClick={() => onCommit(event.event_id, current)}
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
