import type { CaseContext } from '../api/types';
import { formatStayRange, type DateAnchor } from '../domain/dates';

function patientLine(context: CaseContext): string {
  const parts: string[] = [];
  if (context.sex) parts.push(context.sex.charAt(0).toUpperCase() + context.sex.slice(1));
  if (context.age !== null) parts.push(`${context.age} let`);
  if (context.diagnosis_code) parts.push(context.diagnosis_code);
  return parts.join(', ');
}

export function CaseHeader({
  context,
  anchor,
}: {
  context: CaseContext;
  anchor: DateAnchor | null;
}) {
  const procedure = context.operation_titles[0] ?? 'Operace neuvedena';
  const patient = patientLine(context);

  return (
    <header className="case-doc-header">
      <h1>Případ {context.case_id}</h1>
      {patient ? <p className="case-doc-header__meta">{patient}</p> : null}
      <p className="case-doc-header__procedure">{procedure}</p>
      <p className="case-doc-header__meta">
        Hospitalizace {formatStayRange(context.admit_day, context.discharge_day, anchor)}
      </p>
    </header>
  );
}
