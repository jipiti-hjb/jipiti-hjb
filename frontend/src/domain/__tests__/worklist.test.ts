import { describe, expect, it } from 'vitest';
import type { CaseSummary } from '../../api/types';
import { sortCases } from '../worklist';

function item(caseId: string, overrides: Partial<CaseSummary> = {}): CaseSummary {
  return {
    case_id: caseId,
    status: 'preliminary',
    traffic_light: 'Yellow',
    grade: 'I',
    candidate_set: ['I'],
    cci: null,
    version: 1,
    signed_by: null,
    finding_count: 0,
    event_count: 0,
    open_review_count: 0,
    missing_information_count: 0,
    ungrounded_evidence: false,
    ...overrides,
  };
}

describe('worklist sorting', () => {
  it('sorts case ids numerically', () => {
    const items = [item('SYN-10'), item('SYN-2'), item('SYN-1')];
    expect(sortCases(items, 'case_id', 'ascending').map((row) => row.case_id)).toEqual([
      'SYN-1',
      'SYN-2',
      'SYN-10',
    ]);
  });

  it('sorts by workflow status and open review count', () => {
    const items = [
      item('SYN-3', { status: 'final' }),
      item('SYN-2', { status: 'preliminary', open_review_count: 4 }),
      item('SYN-1', { status: 'amended' }),
      item('SYN-4', { status: 'preliminary', open_review_count: 1 }),
    ];

    expect(sortCases(items, 'status', 'ascending').map((row) => row.case_id)).toEqual([
      'SYN-2',
      'SYN-4',
      'SYN-1',
      'SYN-3',
    ]);
    expect(sortCases(items, 'open_review_count', 'descending').map((row) => row.case_id)).toEqual([
      'SYN-2',
      'SYN-4',
      'SYN-1',
      'SYN-3',
    ]);
  });
});
