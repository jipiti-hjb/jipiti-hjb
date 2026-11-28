import { formatCci } from '../domain/scoring';
import type { ClavienDindoGrade } from '../types/domain';

interface CaseHeaderProps {
  caseId: string;
  age: number | null;
  sex: string | null;
  primaryProcedure: string;
  resolvedCount: number;
  totalFlaggedCount: number;
  totalDocumentsCount: number;
  overallGrade: ClavienDindoGrade;
  overallCci: number;
}

function formatPatientLine(caseId: string, age: number | null, sex: string | null): string {
  const parts: string[] = [caseId];
  if (age !== null) parts.push(`${age} let`);
  if (sex) parts.push(sex);
  return parts.join(', ');
}

export function CaseHeader({
  caseId,
  age,
  sex,
  primaryProcedure,
  resolvedCount,
  totalFlaggedCount,
  totalDocumentsCount,
  overallGrade,
  overallCci,
}: CaseHeaderProps) {
  return (
    <header className="kmr-header" id="appHeader">
      <div className="kmr-header-inner">
        <div className="kmr-header-left">
          <div className="kmr-patient-name">{formatPatientLine(caseId, age, sex)}</div>
          <div className="kmr-patient-sub">{primaryProcedure}</div>
        </div>
        <div className="kmr-header-metrics">
          <div className="kmr-progress-text" id="progressText">
            {resolvedCount} ze {totalFlaggedCount} položek ({totalDocumentsCount} zpráv)
          </div>
          <div className="kmr-grade-pill" aria-label="Celkové hodnocení Clavien-Dindo a CCI">
            <span>
              Clavien-Dindo{' '}
              <strong id="overallCdc" className="kmr-grade-numeral">
                {overallGrade}
              </strong>
            </span>
            <span className="kmr-pill-sep" aria-hidden="true" />
            <span>
              CCI <strong id="overallCci">{formatCci(overallCci)}</strong>
            </span>
          </div>
        </div>
      </div>
    </header>
  );
}
