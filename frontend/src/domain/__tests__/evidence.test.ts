import { describe, expect, it } from 'vitest';
import type { EvidenceSpan, Finding, FindingTriage } from '../../api/types';
import { buildEvidenceLayout } from '../evidence';

function finding(
  id: string,
  triage: FindingTriage,
  spans: EvidenceSpan[],
): Finding {
  return {
    finding_id: id,
    kind: 'deviation',
    content: 'Obsah',
    why: 'Důvod',
    day_offset: 0,
    triage,
    evidence: spans,
    target_finding_ids: [],
  };
}

function span(text: string, start: number | null, end: number | null): EvidenceSpan {
  return { doc_id: 'DOC-1', text, char_start: start, char_end: end };
}

describe('evidence layout', () => {
  const content = 'ABCDEFGHIJ';

  it('uses API offsets when they match the source text', () => {
    const layout = buildEvidenceLayout(content, [
      finding('F1', 'green', [span('CDE', 2, 5)]),
    ]);

    expect(layout.segments).toEqual([
      { start: 2, end: 5, findingIds: ['F1'], triage: 'green' },
    ]);
    expect(layout.ungroundedFindingIds).toEqual([]);
  });

  it('falls back to a text search when offsets are missing', () => {
    const layout = buildEvidenceLayout(content, [
      finding('F1', 'yellow', [span('GH', null, null)]),
    ]);

    expect(layout.segments).toEqual([
      { start: 6, end: 8, findingIds: ['F1'], triage: 'yellow' },
    ]);
  });

  it('merges overlapping spans and keeps every finding id', () => {
    const layout = buildEvidenceLayout(content, [
      finding('F1', 'green', [span('CDEF', 2, 6)]),
      finding('F2', 'yellow', [span('EFGH', 4, 8)]),
    ]);

    expect(layout.segments).toEqual([
      { start: 2, end: 8, findingIds: ['F1', 'F2'], triage: 'yellow' },
    ]);
  });

  it('reports a quote that cannot be found instead of dropping it', () => {
    const layout = buildEvidenceLayout(content, [
      finding('F1', 'yellow', [span('ZNOT', null, null)]),
    ]);

    expect(layout.segments).toEqual([]);
    expect(layout.ungroundedFindingIds).toEqual(['F1']);
  });
});
