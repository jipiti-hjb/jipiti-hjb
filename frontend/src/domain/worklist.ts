import { GRADES, type AssessmentStatus, type CaseSummary } from '../api/types';

export type WorklistSortKey = 'case_id' | 'status' | 'grade' | 'open_review_count';
export type SortDirection = 'ascending' | 'descending';

const collator = new Intl.Collator('cs', { numeric: true, sensitivity: 'base' });

const STATUS_ORDER: Record<AssessmentStatus, number> = {
  preliminary: 0,
  amended: 1,
  final: 2,
};

function compareCaseIds(a: CaseSummary, b: CaseSummary): number {
  return collator.compare(a.case_id, b.case_id);
}

function compare(a: CaseSummary, b: CaseSummary, key: WorklistSortKey): number {
  switch (key) {
    case 'case_id':
      return compareCaseIds(a, b);
    case 'status':
      return STATUS_ORDER[a.status] - STATUS_ORDER[b.status];
    case 'grade': {
      if (a.grade === null || b.grade === null) return 0;
      return GRADES.indexOf(a.grade) - GRADES.indexOf(b.grade);
    }
    case 'open_review_count':
      return a.open_review_count - b.open_review_count;
  }
}

export function sortCases(
  items: readonly CaseSummary[],
  key: WorklistSortKey,
  direction: SortDirection,
): CaseSummary[] {
  const factor = direction === 'ascending' ? 1 : -1;
  return [...items].sort((a, b) => {
    if (key === 'grade' && (a.grade === null || b.grade === null)) {
      if (a.grade === b.grade) return compareCaseIds(a, b);
      return a.grade === null ? 1 : -1;
    }
    return factor * compare(a, b, key) || compareCaseIds(a, b);
  });
}
