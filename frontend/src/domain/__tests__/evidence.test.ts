import { describe, expect, it } from 'vitest';
import type { EvidenceSpan, Finding } from '../../api/types';
import { buildEvidenceLayout } from '../evidence';

function finding(id: string, spans: EvidenceSpan[]): Finding {
  return {
    finding_id: id,
    kind: 'deviation',
    content: 'Obsah',
    why: 'Důvod',
    day_offset: 0,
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
      finding('F1', [span('CDE', 2, 5)]),
    ]);

    expect(layout.segments).toEqual([
      { start: 2, end: 5, findingIds: ['F1'] },
    ]);
    expect(layout.ungroundedFindingIds).toEqual([]);
  });

  it('falls back to a text search when offsets are missing', () => {
    const layout = buildEvidenceLayout(content, [
      finding('F1', [span('GH', null, null)]),
    ]);

    expect(layout.segments).toEqual([
      { start: 6, end: 8, findingIds: ['F1'] },
    ]);
  });

  it('merges overlapping spans and keeps every finding id', () => {
    const layout = buildEvidenceLayout(content, [
      finding('F1', [span('CDEF', 2, 6)]),
      finding('F2', [span('EFGH', 4, 8)]),
    ]);

    expect(layout.segments).toEqual([
      { start: 2, end: 8, findingIds: ['F1', 'F2'] },
    ]);
  });

  it('reports a quote that cannot be found instead of dropping it', () => {
    const layout = buildEvidenceLayout(content, [
      finding('F1', [span('ZNOT', null, null)]),
    ]);

    expect(layout.segments).toEqual([]);
    expect(layout.ungroundedFindingIds).toEqual(['F1']);
  });
});
