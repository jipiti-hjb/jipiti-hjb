import { useEffect, useRef, useState } from 'react';
import { GovButton } from '@gov-design-system-ce/react';
import type { Grade, QualityAssessment, SignOffRequest } from '../api/types';
import { GRADES } from '../api/types';
import { formatCci, gradeLabel } from '../domain/labels';
import {
  buildFindingReviewInputs,
  isReviewComplete,
  reviewedYellowCount,
  unresolvedYellowFindings,
  yellowFindings,
  type ReviewDraft,
} from '../domain/review';

const PRACTITIONER = 'Practitioner/demo';

interface SignOffDialogProps {
  open: boolean;
  assessment: QualityAssessment;
  reviews: Record<string, ReviewDraft>;
  submitting: boolean;
  error: string | null;
  onSubmit: (payload: SignOffRequest) => Promise<void>;
  onClose: () => void;
}

export function SignOffDialog({
  open,
  assessment,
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
      setSelectedGrade(assessment.grade ?? assessment.candidate_set[0] ?? null);
      setComment('');
      if (!dialog.open) dialog.showModal();
    } else if (dialog.open) {
      dialog.close();
    }
  }, [open, assessment]);

  const yellow = yellowFindings(assessment.findings);
  const unresolved = unresolvedYellowFindings(assessment.findings, reviews);
  const reviewed = reviewedYellowCount(assessment.findings, reviews);
  const incomplete = Object.entries(reviews)
    .filter(([, draft]) => draft.decision !== undefined && !isReviewComplete(draft))
    .map(([findingId]) => findingId);
  const isManualCorrection =
    assessment.status === 'preliminary' &&
    selectedGrade !== null &&
    !assessment.candidate_set.includes(selectedGrade);
  const requiresComment = assessment.ungrounded_evidence || isManualCorrection;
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
      finding_reviews: buildFindingReviewInputs(reviews),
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
        <div>
          <h2 id="signoff-title">
            {assessment.status === 'preliminary' ? 'Převzít klasifikaci' : 'Upravit klasifikaci'}
          </h2>
          <p className="muted">Verze {assessment.version}</p>
        </div>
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
        <div className="signoff__grades">
          <div>
            <p className="signoff__label">Výsledný stupeň</p>
            <p className="signoff__value">{gradeLabel(selectedGrade)}</p>
            <p className="muted">CCI {formatCci(assessment.cci)}</p>
          </div>
          <div className="field">
            <label htmlFor="signoff-grade">Změnit stupeň</label>
            <select
              id="signoff-grade"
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
          </div>
        </div>

        <p className="muted">
          {assessment.candidate_set.length > 0
            ? `Model navrhl: ${assessment.candidate_set.join(', ')}.`
            : 'Model stupeň neurčil.'}
        </p>

        <div className="signoff__reviews">
          <p className="signoff__label">Kontrola zjištění</p>
          {yellow.length === 0 ? (
            <p>Model označil všechna zjištění jako jistá.</p>
          ) : (
            <p>
              {reviewed} z {yellow.length} nejistých zjištění rozhodnuto.
            </p>
          )}
          {unresolved.length > 0 ? (
            <p className="signoff__blocker" role="status">
              Před převzetím rozhodněte všechna nejistá zjištění.
            </p>
          ) : null}
          {incomplete.length > 0 ? (
            <p className="signoff__blocker" role="status">
              Doplňte důvod u zamítnutých zjištění a u zjištění, která nelze rozhodnout.
            </p>
          ) : null}
        </div>

        <div className="field">
          <label htmlFor="signoff-comment">Komentář</label>
          <textarea
            id="signoff-comment"
            rows={3}
            value={comment}
            disabled={submitting}
            aria-required={requiresComment}
            onChange={(event) => setComment(event.target.value)}
          />
          <p className="field__hint">
            {assessment.ungrounded_evidence
              ? 'Povinný: některé citace se nepodařilo ověřit.'
              : isManualCorrection
                ? 'Povinný: měníte stupeň mimo kandidátní množinu modelu.'
                : 'Nepovinný.'}
          </p>
        </div>

        <p className="signoff__audit">
          Převzetím se uloží vaše jméno, čas a rozhodnutí k nejistým zjištěním. Původní
          návrh zůstane v historii.
        </p>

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
