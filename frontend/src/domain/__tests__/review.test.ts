import { describe, expect, it } from 'vitest';
import type {
  CaseDocument,
  ComplicationEvent,
  EventAssessment,
  Finding,
  QualityAssessment,
} from '../../api/types';
import {
  buildEventReviewInputs,
  eventNeedsReview,
  groupFindingsIntoEvents,
  initialReviewDrafts,
  isReviewComplete,
  openEvents,
  orderFindingsByDocument,
  reviewedCaseGrade,
  reviewedEventCount,
  unresolvedEvents,
} from '../review';

function finding(
  id: string,
  kind: Finding['kind'] = 'deviation',
  targets: string[] = [],
  docId = 'DOC-1',
  start = 0,
): Finding {
  return {
    finding_id: id,
    kind,
    content: `Obsah ${id}`,
    why: `Důvod ${id}`,
    day_offset: 0,
    evidence: [{ doc_id: docId, text: 'text', char_start: start, char_end: start + 4 }],
    target_finding_ids: targets,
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

function eventAssessment(overrides: Partial<EventAssessment> = {}): EventAssessment {
  return {
    grade: 'IIIb',
    candidate_grades: ['IIIb'],
    why: 'Revize v celkové anestezii.',
    missing_information: [],
    ...overrides,
  };
}

function complicationEvent(
  id: string,
  findingIds: string[],
  assessment = eventAssessment(),
): ComplicationEvent {
  return { event_id: id, finding_ids: findingIds, assessment };
}

function assessment(overrides: Partial<QualityAssessment> = {}): QualityAssessment {
  const findings = [
    finding('F1', 'deviation', [], 'DOC-1', 10),
    finding('F2', 'intervention', ['F1'], 'DOC-1', 20),
    finding('F3', 'deviation', [], 'DOC-2', 0),
    finding('F4', 'intervention', ['F3'], 'DOC-2', 10),
    finding('F5', 'context', [], 'DOC-2', 20),
  ];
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
    findings,
    events: [
      complicationEvent('E1', ['F1', 'F2']),
      complicationEvent('E2', ['F3', 'F4'], eventAssessment({ grade: 'I', candidate_grades: ['I'] })),
    ],
    why: '',
    missing_information: [],
    event_reviews: [],
    signed_by: null,
    original_ai_draft_id: null,
    replaces_assessment_id: null,
    ungrounded_evidence: false,
    ...overrides,
  };
}

describe('event review workflow', () => {
  it('uses the backend event grouping and orders events by document position', () => {
    const data = assessment();
    data.events = [
      complicationEvent('E2', ['F3', 'F4'], eventAssessment({ grade: 'I', candidate_grades: ['I'] })),
      complicationEvent('E1', ['F1', 'F2']),
    ];

    const events = groupFindingsIntoEvents(
      data.findings,
      data.events,
      [document('DOC-1', 0), document('DOC-2', 1)],
    );

    expect(events.map((event) => event.event_id)).toEqual(['E1', 'E2']);
    expect(events[0]!.findings.map((item) => item.finding_id)).toEqual(['F1', 'F2']);
    expect(events[0]!.assessment?.grade).toBe('IIIb');
  });

  it('groups findings client-side when a final assessment has no events', () => {
    const data = assessment();
    const events = groupFindingsIntoEvents(
      data.findings,
      [],
      [document('DOC-1', 0), document('DOC-2', 1)],
    );

    expect(events.map((event) => event.event_id)).toEqual(['E1', 'E2']);
    expect(events[0]!.finding_ids).toEqual(['F1', 'F2']);
    expect(events[1]!.finding_ids).toEqual(['F3', 'F4']);
    expect(events[0]!.assessment).toBeNull();
    expect(events.flatMap((event) => event.finding_ids)).not.toContain('F5');
  });

  it('treats only unresolved, multi-candidate, or missing-information events as open', () => {
    const clear = { event_id: 'E1', finding_ids: ['F1'], assessment: eventAssessment(), findings: [] };
    const unresolved = {
      ...clear,
      event_id: 'E2',
      assessment: eventAssessment({ grade: null, candidate_grades: ['I', 'II'], missing_information: ['x'] }),
    };
    const withMissing = {
      ...clear,
      event_id: 'E3',
      assessment: eventAssessment({ missing_information: ['anestezie'] }),
    };

    expect(eventNeedsReview(clear)).toBe(false);
    expect(eventNeedsReview(unresolved)).toBe(true);
    expect(eventNeedsReview(withMissing)).toBe(true);
    expect(openEvents([clear, unresolved, withMissing]).map((event) => event.event_id)).toEqual([
      'E2',
      'E3',
    ]);
  });

  it('starts from persisted event reviews and ignores reviews for absent events', () => {
    const data = assessment({
      event_reviews: [
        {
          event_id: 'E1',
          decision: 'confirmed',
          comment: '',
          practitioner: 'Practitioner/demo',
          reviewed_at: '2026-01-01T00:00:00Z',
        },
      ],
    });

    expect(initialReviewDrafts(data)).toEqual({
      E1: { decision: 'confirmed', comment: '' },
    });

    expect(
      buildEventReviewInputs(
        [
          { event_id: 'E1', finding_ids: ['F1'], assessment: eventAssessment(), findings: [] },
        ],
        initialReviewDrafts(data),
      ),
    ).toEqual([{ event_id: 'E1', decision: 'confirmed', comment: '' }]);
  });

  it('carries an edited event grade into the review and the case suggestion', () => {
    const data = assessment();
    const events = groupFindingsIntoEvents(
      data.findings,
      data.events,
      [document('DOC-1', 0), document('DOC-2', 1)],
    );
    const drafts = {
      E1: { decision: 'confirmed' as const, grade: 'II' as const, comment: '' },
      E2: { decision: 'confirmed' as const, grade: 'V' as const, comment: '' },
    };

    expect(reviewedCaseGrade(events, drafts)).toBe('V');
    expect(buildEventReviewInputs(events, drafts)).toEqual([
      { event_id: 'E1', decision: 'confirmed', grade: 'II', comment: '' },
      { event_id: 'E2', decision: 'confirmed', grade: 'V', comment: '' },
    ]);
  });

  it('counts open events, not findings', () => {
    const data = assessment({
      events: [
        complicationEvent(
          'E1',
          ['F1', 'F2'],
          eventAssessment({ grade: null, candidate_grades: ['IIIa', 'IIIb'], missing_information: ['x'] }),
        ),
        complicationEvent(
          'E2',
          ['F3', 'F4'],
          eventAssessment({ grade: null, candidate_grades: ['I', 'II'], missing_information: ['y'] }),
        ),
      ],
    });
    const events = groupFindingsIntoEvents(
      data.findings,
      data.events,
      [document('DOC-1', 0), document('DOC-2', 1)],
    );
    const drafts = { E1: { decision: 'confirmed' as const, comment: '' } };

    expect(unresolvedEvents(events, drafts).map((event) => event.event_id)).toEqual(['E2']);
    expect(reviewedEventCount(events, drafts)).toBe(1);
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
        finding('F-LATE', 'deviation', [], 'DOC-2', 0),
        finding('F-EARLY', 'deviation', [], 'DOC-1', 10),
        finding('F-FIRST', 'deviation', [], 'DOC-1', 2),
      ],
      documents,
    );

    expect(ordered.map((item) => item.finding_id)).toEqual(['F-FIRST', 'F-EARLY', 'F-LATE']);
  });

  it('does not send reviews for derived events without an AI assessment', () => {
    expect(
      buildEventReviewInputs(
        [
          { event_id: 'E1', finding_ids: ['F1'], assessment: null, findings: [] },
          { event_id: 'E2', finding_ids: ['F2'], assessment: eventAssessment(), findings: [] },
        ],
        {
          E1: { decision: 'confirmed', comment: '' },
          E2: { decision: 'confirmed', comment: '' },
        },
      ),
    ).toEqual([{ event_id: 'E2', decision: 'confirmed', comment: '' }]);
  });

  it('builds trimmed review payloads and skips untouched events', () => {
    expect(
      buildEventReviewInputs(
        [
          { event_id: 'E1', finding_ids: ['F1'], assessment: eventAssessment(), findings: [] },
          { event_id: 'E2', finding_ids: ['F2'], assessment: eventAssessment(), findings: [] },
        ],
        {
          E1: { decision: 'confirmed', comment: '  ' },
          E2: { decision: 'dismissed', comment: '  Není pooperační komplikace.  ' },
        },
      ),
    ).toEqual([
      { event_id: 'E1', decision: 'confirmed', comment: '' },
      { event_id: 'E2', decision: 'dismissed', comment: 'Není pooperační komplikace.' },
    ]);
  });
});
