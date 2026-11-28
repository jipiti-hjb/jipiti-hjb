import { useEffect, useRef } from 'react';
import { GovButton } from '@gov-design-system-ce/react';
import { formatCci, formatShortDay } from '../domain/scoring';
import type { AssessmentStatus, ClavienDindoGrade, ComplicationEvent } from '../types/domain';

interface SignOffDialogProps {
  open: boolean;
  caseId: string;
  admitDay: number;
  dischargeDay: number;
  totalDocumentsCount: number;
  assessmentStatus: AssessmentStatus;
  overallGrade: ClavienDindoGrade;
  overallCci: number;
  events: readonly ComplicationEvent[];
  suffixD: boolean;
  submitting: boolean;
  submitError: string | null;
  onToggleSuffixD: (checked: boolean) => void;
  onClose: () => void;
  onConfirmSave: () => void;
}

export function SignOffDialog({
  open,
  caseId,
  admitDay,
  dischargeDay,
  totalDocumentsCount,
  assessmentStatus,
  overallGrade,
  overallCci,
  events,
  suffixD,
  submitting,
  submitError,
  onToggleSuffixD,
  onClose,
  onConfirmSave,
}: SignOffDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open) {
      if (!dialog.open) {
        if (typeof dialog.showModal === 'function') {
          dialog.showModal();
        } else {
          dialog.setAttribute('open', '');
        }
      }
    } else if (dialog.open) {
      if (typeof dialog.close === 'function') {
        dialog.close();
      } else {
        dialog.removeAttribute('open');
      }
    }
  }, [open]);

  const isPreliminary = assessmentStatus === 'preliminary';
  const displayGrade = suffixD && overallGrade !== '0' ? `${overallGrade}d` : overallGrade;

  return (
    <dialog
      ref={dialogRef}
      className="kmr-dialog"
      aria-labelledby="signOffDialogTitle"
      onCancel={(e) => {
        e.preventDefault();
        if (!submitting) onClose();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current && !submitting) {
          onClose();
        }
      }}
    >
      <div className="kmr-dialog-body">
        <div className="kmr-dialog-head">
          <div>
            <h2 className="kmr-dialog-title" id="signOffDialogTitle">
              {isPreliminary ? 'Potvrzení klasifikace' : 'Potvrzení revize'}
            </h2>
            <div className="kmr-dialog-sub">
              {caseId}, {formatShortDay(admitDay)} až {formatShortDay(dischargeDay)} ({totalDocumentsCount}{' '}
              zpráv)
            </div>
          </div>
          <button
            type="button"
            className="kmr-close-btn"
            aria-label="Zavřít"
            disabled={submitting}
            onClick={onClose}
          >
            <svg
              width="18"
              height="18"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.8"
              aria-hidden="true"
            >
              <path d="M18 6 6 18M6 6l12 12" />
            </svg>
          </button>
        </div>

        <div className="kmr-hero-strip">
          <div>
            <div className="kmr-hero-label">Clavien-Dindo</div>
            <div className="kmr-hero-grade">{displayGrade}</div>
          </div>
          <div className="kmr-hero-right">
            <div className="kmr-hero-sublabel">CCI (Slankamenac)</div>
            <div className="kmr-hero-count">{formatCci(overallCci)}</div>
          </div>
        </div>

        <div>
          <div className="kmr-ev-heading">Complication Events (vstup do CCI)</div>
          <div className="kmr-ev-items">
            {events.length > 0 ? (
              events.map((ev) => (
                <div key={ev.eventId} className="kmr-ev-row">
                  <span>
                    {ev.label} ({ev.days.join(', ')})
                  </span>
                  <span className="kmr-ev-grade">{ev.grade}</span>
                </div>
              ))
            ) : (
              <div className="kmr-ev-row">
                <span>Bez pooperační komplikace</span>
                <span className="kmr-ev-grade">0</span>
              </div>
            )}
          </div>
        </div>

        <label className="kmr-cb-label">
          <input
            type="checkbox"
            checked={suffixD}
            disabled={submitting}
            onChange={(e) => onToggleSuffixD(e.target.checked)}
          />
          <span>Přetrvávající postižení při propuštění (sufix „d“)</span>
        </label>

        <div className="kmr-fhir-note">
          {isPreliminary
            ? 'Uložením zapíšete výsledek do FHIR a toto okno se zavře.'
            : 'Uložením vznikne revidovaná verze (amended) v FHIR a toto okno se zavře.'}
        </div>

        {submitError && (
          <div className="kmr-inline-error" role="alert">
            {submitError}
          </div>
        )}

        <div className="kmr-dialog-actions">
          <GovButton
            type="outlined"
            color="primary"
            size="m"
            nativeType="button"
            disabled={submitting}
            className="kmr-btn"
            onClick={onClose}
          >
            Zpět
          </GovButton>
          <GovButton
            type="solid"
            color="primary"
            size="m"
            nativeType="button"
            disabled={submitting}
            loading={submitting ? 'true' : undefined}
            className="kmr-btn"
            onClick={onConfirmSave}
          >
            {isPreliminary ? 'Uložit do FHIR' : 'Uložit revizi do FHIR'}
          </GovButton>
        </div>
      </div>
    </dialog>
  );
}
