import type {
  AssessmentStatus,
  FindingKind,
  FindingTriage,
  Grade,
  ReviewDecision,
} from '../api/types';

const DOCUMENT_TYPE_LABELS: Record<string, string> = {
  'AMB.Karta': 'Ambulantní karta',
  'AMB.Zaznam': 'Ambulantní záznam',
  'INP.Epikriza': 'Epikríza',
  'INP.HospZprava': 'Hospitalizační zpráva',
  'INP.PrijmaciZprava': 'Přijímací zpráva',
  'INP.ZaverecnaZprava': 'Závěrečná zpráva',
  'LAB.Metoda': 'Laboratorní výsledek',
  'LAB.Zadanka': 'Laboratorní žádanka',
  'OPE.Protokol': 'Operační protokol',
  'PAC.Alergie': 'Alergie',
  'PAC.Anamneza': 'Anamnéza',
  'RIS.Nalez': 'Radiologický nález',
  'RIS.Vysetreni': 'Vyšetření',
  'RIS.Zadanka': 'Žádanka na vyšetření',
};

const KIND_LABELS: Record<FindingKind, string> = {
  deviation: 'Odchylka',
  intervention: 'Intervence',
  context: 'Kontext',
};

const STATUS_LABELS: Record<AssessmentStatus, string> = {
  preliminary: 'Ke kontrole',
  final: 'Převzato',
  amended: 'Upraveno',
};

const DECISION_LABELS: Record<ReviewDecision, string> = {
  confirmed: 'Potvrzeno',
  dismissed: 'Zamítnuto',
  needs_information: 'Nelze rozhodnout',
};

const czechNumber = new Intl.NumberFormat('cs-CZ', {
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});

export function documentTypeLabel(type: string): string {
  return DOCUMENT_TYPE_LABELS[type] ?? type;
}

export function kindLabel(kind: FindingKind): string {
  return KIND_LABELS[kind];
}

export function statusLabel(status: AssessmentStatus): string {
  return STATUS_LABELS[status];
}

export function decisionLabel(decision: ReviewDecision): string {
  return DECISION_LABELS[decision];
}

export function triageLabel(triage: FindingTriage): string {
  return triage === 'green' ? 'Model si je jistý' : 'Model si není jistý';
}

export function gradeLabel(grade: Grade | null): string {
  return grade ?? 'Neurčeno';
}

export function formatCci(cci: number | null): string {
  return cci === null ? 'neuvedeno' : czechNumber.format(cci);
}

export function signedByLabel(signedBy: string | null): string {
  if (!signedBy) return '';
  if (signedBy === 'Practitioner/demo') return 'MUDr. Jan Novák (demo)';
  return signedBy.replace(/^Practitioner\//, '');
}
