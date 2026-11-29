import { describe, expect, it } from 'vitest';
import type { CaseDocument, Finding, QualityAssessment } from '../../api/types';
import {
  buildFindingReviewInputs,
  initialReviewDrafts,
  isReviewComplete,
  orderFindingsByDocument,
  reviewedYellowCount,
  unresolvedYellowFindings,
} from '../review';

function finding(id: string, triage: Finding['triage']): Finding {
  return {
    finding_id: id,
    kind: 'deviation',
    content: 'Obsah',
    why: 'Důvod',
    day_offset: 0,
    triage,
    evidence: [{ doc_id: 'DOC-1', text: 'text', char_start: 0, char_end: 4 }],
    target_finding_ids: [],
  };
}

function document(docId: string, dayOffset: number): CaseDocument {
  return {
    doc_id: docId,
    doc_type: 'INP.Epikriza',
    day_offset: dayOffset,
    time_label: '08:00',
    date_raw: '',
    description: '',
    content: 'Text',
  };
}

function findingAt(id: string, docId: string, start: number): Finding {
  return {
    ...finding(id, 'yellow'),
    evidence: [{ doc_id: docId, text: 'text', char_start: start, char_end: start + 4 }],
  };
}

function assessment(): QualityAssessment {
  return {
    assessment_id: 'CASE-1-qa-v1-preliminary',
    case_id: 'CASE-1',
    version: 1,
    status: 'preliminary',
    traffic_light: 'Yellow',
    explanation_cs: '',
    grade: 'IIIb',
    candidate_set: ['IIIb'],
    cci: 33.7,
    findings: [finding('F1', 'yellow'), finding('F2', 'green'), finding('F3', 'yellow')],
    why: '',
    missing_information: [],
    finding_reviews: [],
    signed_by: null,
    original_ai_draft_id: null,
    replaces_assessment_id: null,
    ungrounded_evidence: false,
  };
}

describe('review workflow', () => {
  it('starts from persisted reviews', () => {
    const data = assessment();
    data.finding_reviews = [
      {
        finding_id: 'F1',
        decision: 'confirmed',
        comment: '',
        practitioner: 'Practitioner/demo',
        reviewed_at: '2026-01-01T00:00:00Z',
      },
    ];

    expect(initialReviewDrafts(data)).toEqual({
      F1: { decision: 'confirmed', comment: '' },
    });
  });

  it('counts only yellow findings as review tasks', () => {
    const data = assessment();
    const drafts = { F1: { decision: 'confirmed' as const, comment: '' } };

    expect(unresolvedYellowFindings(data.findings, drafts).map((item) => item.finding_id)).toEqual([
      'F3',
    ]);
    expect(reviewedYellowCount(data.findings, drafts)).toBe(1);
  });

  it('does not treat context findings as review tasks', () => {
    const data = assessment();
    data.findings = [...data.findings, { ...finding('F4', 'yellow'), kind: 'context' }];
    data.finding_reviews = [
      {
        finding_id: 'F4',
        decision: 'confirmed',
        comment: '',
        practitioner: 'Practitioner/demo',
        reviewed_at: '2026-01-01T00:00:00Z',
      },
    ];

    expect(unresolvedYellowFindings(data.findings, {}).map((item) => item.finding_id)).toEqual([
      'F1',
      'F3',
    ]);
    expect(reviewedYellowCount(data.findings, {})).toBe(0);
    expect(initialReviewDrafts(data)).toEqual({});
  });

  it('requires a reason for dismissed and needs_information decisions', () => {
    expect(isReviewComplete({ decision: 'confirmed', comment: '' })).toBe(true);
    expect(isReviewComplete({ decision: 'dismissed', comment: '' })).toBe(false);
    expect(isReviewComplete({ decision: 'dismissed', comment: 'Není komplikace.' })).toBe(true);
    expect(isReviewComplete({ decision: 'needs_information', comment: '  ' })).toBe(false);
  });

  it('orders findings by their first evidence position in the document', () => {
    const documents = [document('DOC-1', 0), document('DOC-2', 1)];
    const ordered = orderFindingsByDocument(
      [
        findingAt('F-LATE', 'DOC-2', 0),
        findingAt('F-EARLY', 'DOC-1', 10),
        findingAt('F-FIRST', 'DOC-1', 2),
      ],
      documents,
    );

    expect(ordered.map((item) => item.finding_id)).toEqual(['F-FIRST', 'F-EARLY', 'F-LATE']);
  });

  it('builds trimmed review payloads and skips untouched findings', () => {
    expect(
      buildFindingReviewInputs({
        F1: { decision: 'confirmed', comment: '  ' },
        F3: { decision: 'dismissed', comment: '  Není pooperační komplikace.  ' },
        F4: { comment: 'rozpracované' },
      }),
    ).toEqual([
      { finding_id: 'F1', decision: 'confirmed', comment: '' },
      { finding_id: 'F3', decision: 'dismissed', comment: 'Není pooperační komplikace.' },
    ]);
  });
});
