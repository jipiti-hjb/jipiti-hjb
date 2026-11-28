import { GovButton } from '@gov-design-system-ce/react';
import { formatCci } from '../domain/scoring';
import type { AssessmentStatus } from '../types/domain';

interface ClosedScreenProps {
  caseId: string;
  finalGradeLabel: string;
  finalCci: number;
  status: AssessmentStatus;
  onReopenAmend: () => void;
  onReload: () => void;
}

export function ClosedScreen({
  caseId,
  finalGradeLabel,
  finalCci,
  status,
  onReopenAmend,
  onReload,
}: ClosedScreenProps) {
  return (
    <section className="kmr-status-card" aria-live="polite">
      <h1 className="kmr-status-title">
        {status === 'final' ? 'Klasifikace uložena do FHIR' : 'Revize uložena do FHIR'}
      </h1>
      <div className="kmr-status-sub">
        {caseId} · Clavien-Dindo <strong className="kmr-saved-grade">{finalGradeLabel}</strong> · CCI{' '}
        {formatCci(finalCci)}
      </div>
      <div className="kmr-status-hint">
        V ostrém provozu se okno automaticky zavře zpět do nemocničního systému.
      </div>
      <div className="kmr-status-actions">
        <GovButton
          type="solid"
          color="primary"
          size="m"
          nativeType="button"
          className="kmr-btn"
          onClick={onReopenAmend}
        >
          Otevřít podepsaný případ (amended)
        </GovButton>
        <GovButton
          type="outlined"
          color="primary"
          size="m"
          nativeType="button"
          className="kmr-btn"
          onClick={onReload}
        >
          Načíst případ znovu
        </GovButton>
      </div>
    </section>
  );
}
