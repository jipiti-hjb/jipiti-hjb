import { useEffect, useRef, useState } from 'react';
import { GovButton } from '@gov-design-system-ce/react';
import type { Grade, QualityAssessment, SignOffRequest } from '../api/types';
import { GRADES } from '../api/types';
import { formatCci, gradeLabel } from '../domain/labels';
import {
  buildEventReviewInputs,
  eventGrade,
  eventNeedsReview,
  isReviewComplete,
  openEvents,
  reviewedCaseGrade,
  reviewedEventCount,
  unresolvedEvents,
  type ReviewDraft,
  type ReviewEvent,
} from '../domain/review';

const PRACTITIONER = 'Practitioner/demo';

interface SignOffDialogProps {
  open: boolean;
  assessment: QualityAssessment;
  events: readonly ReviewEvent[];
  reviews: Record<string, ReviewDraft>;
  submitting: boolean;
  error: string | null;
  onSubmit: (payload: SignOffRequest) => Promise<void>;
  onClose: () => void;
}

export function SignOffDialog({
  open,
  assessment,
  events,
  reviews,
  submitting,
  error,
  onSubmit,
  onClose,
}: SignOffDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [selectedGrade, setSelectedGrade] = useState<Grade | null>(null);
  const [comment, setComment] = useState('');

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      setSelectedGrade(
        reviewedCaseGrade(events, reviews) ??
          assessment.grade ??
          assessment.candidate_set[0] ??
          null,
      );
      setComment('');
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [open, assessment]);

  const openList = openEvents(events);
  const listedEvents = events.filter(
    (event) =>
      event.assessment !== null &&
      (eventNeedsReview(event) || reviews[event.event_id]?.grade !== undefined),
  );
  const unresolved = unresolvedEvents(events, reviews);
  const reviewed = reviewedEventCount(events, reviews);
  const incomplete = Object.entries(reviews)
    .filter(([, draft]) => draft.decision !== undefined && !isReviewComplete(draft))
    .map(([eventId]) => eventId);
  const isManualCorrection =
    assessment.status === 'preliminary' &&
    selectedGrade !== null &&
    !assessment.candidate_set.includes(selectedGrade);
  const requiresComment = assessment.ungrounded_evidence || isManualCorrection;
  const requiredCommentHint = assessment.ungrounded_evidence
    ? 'Povinný: některé citace se nepodařilo ověřit.'
    : 'Povinný: měníte stupeň mimo kandidátní množinu modelu.';
  const commentInput = (
    <textarea
      id="signoff-comment"
      rows={3}
      value={comment}
      disabled={submitting}
      aria-required={requiresComment}
      aria-label="Komentář"
      onChange={(event) => setComment(event.target.value)}
    />
  );
  const canSubmit =
    selectedGrade !== null &&
    unresolved.length === 0 &&
    incomplete.length === 0 &&
    (!requiresComment || comment.trim().length > 0) &&
    !submitting;

  function submit() {
    if (!canSubmit || selectedGrade === null) return;
    const action =
      assessment.status === 'preliminary'
        ? assessment.candidate_set.includes(selectedGrade)
          ? 'select'
          : 'correct'
        : 'amend';
    void onSubmit({
      action,
      practitioner: PRACTITIONER,
      grade: selectedGrade,
      comment_cs: comment.trim(),
      event_reviews: buildEventReviewInputs(events, reviews),
    });
  }

  return (
    <dialog
      ref={dialogRef}
      className="signoff"
      aria-labelledby="signoff-title"
      onCancel={(event) => {
        event.preventDefault();
        if (!submitting) onClose();
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current && !submitting) onClose();
      }}
    >
      <div className="signoff__head">
        <h2 id="signoff-title">
          {assessment.status === 'preliminary' ? 'Převzít klasifikaci' : 'Upravit klasifikaci'}
        </h2>
        <button
          type="button"
          className="icon-button"
          aria-label="Zavřít dialog"
          disabled={submitting}
          onClick={onClose}
        >
          <svg viewBox="0 0 20 20" width="18" height="18" aria-hidden="true">
            <path d="M5 5l10 10M15 5L5 15" fill="none" stroke="currentColor" strokeWidth="1.6" />
          </svg>
        </button>
      </div>

      <div className="signoff__body">
        <div className="signoff__grade">
          <select
            id="signoff-grade"
            className="signoff__grade-select"
            value={selectedGrade ?? ''}
            disabled={submitting}
            onChange={(event) =>
              setSelectedGrade(event.target.value ? (event.target.value as Grade) : null)
            }
          >
            <option value="" disabled>
              Vyberte stupeň
            </option>
            {GRADES.map((grade) => (
              <option key={grade} value={grade}>
                {grade}
              </option>
            ))}
          </select>
          <p className="signoff__cci">
            CCI {formatCci(assessment.cci)}
            <span className="info-tip">
              <button
                type="button"
                className="info-tip__button"
                aria-label="Vysvětlení CCI"
                aria-describedby="signoff-cci-help"
              >
                i
              </button>
              <span id="signoff-cci-help" role="tooltip" className="info-tip__text">
                Comprehensive Complication Index: souhrnná závažnost pooperačních
                komplikací na škále 0 až 100, kde 0 znamená bez komplikací a 100 úmrtí.
              </span>
            </span>
          </p>
        </div>

        {openList.length > 0 ? (
          <div className="signoff__reviews">
            <p className="signoff__label">Kontrola událostí</p>
            <p>
              {reviewed} z {openList.length} událostí rozhodnuto.
            </p>
            {listedEvents.length > 0 ? (
              <ul className="signoff__event-list">
                {listedEvents.map((event) => (
                  <li key={event.event_id}>
                    <span>Událost {event.event_id}</span>
                    <span>
                      {event.assessment
                        ? gradeLabel(eventGrade(event, reviews[event.event_id]))
                        : 'Převzato'}
                      {event.assessment && event.assessment.candidate_grades.length > 1
                        ? ` (${event.assessment.candidate_grades.join(' / ')})`
                        : ''}
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
            {unresolved.length > 0 ? (
              <p className="signoff__blocker" role="status">
                Před převzetím rozhodněte všechny otevřené události.
              </p>
            ) : null}
            {incomplete.length > 0 ? (
              <p className="signoff__blocker" role="status">
                Doplňte důvod u zamítnutých událostí a u událostí, které nelze rozhodnout.
              </p>
            ) : null}
          </div>
        ) : null}

        {requiresComment ? (
          <div className="field">
            <label htmlFor="signoff-comment">Komentář</label>
            {commentInput}
            <p className="field__hint">{requiredCommentHint}</p>
          </div>
        ) : (
          <details className="signoff__comment">
            <summary className="signoff__comment-summary">
              <span>Komentář</span>
              <span className="signoff__comment-hint">Nepovinný.</span>
              <svg
                className="signoff__comment-chevron"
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
            </summary>
            <div className="field">{commentInput}</div>
          </details>
        )}

        {error ? (
          <p className="form-error" role="alert">
            {error}
          </p>
        ) : null}
      </div>

      <div className="signoff__foot">
        <GovButton
          type="outlined"
          color="primary"
          size="m"
          nativeType="button"
          disabled={submitting}
          onClick={onClose}
        >
          Zrušit
        </GovButton>
        <GovButton
          type="solid"
          color="primary"
          size="m"
          nativeType="button"
          disabled={!canSubmit}
          onClick={submit}
        >
          {assessment.status === 'preliminary' ? 'Převzít a uložit' : 'Uložit opravu'}
        </GovButton>
      </div>
    </dialog>
  );
}
