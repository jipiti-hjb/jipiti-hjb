import { GRADES, type Grade } from '../api/types';
import type {
  CaseDocument,
  ComplicationEvent,
  EventReviewInput,
  Finding,
  QualityAssessment,
  ReviewDecision,
} from '../api/types';

export interface ReviewDraft {
  decision?: ReviewDecision;
  grade?: Grade;
  comment: string;
}

export interface ReviewEvent {
  event_id: string;
  finding_ids: string[];
  assessment: ComplicationEvent['assessment'] | null;
  findings: Finding[];
}

export type ReviewState =
  | 'open'
  | 'clear'
  | 'confirmed'
  | 'dismissed'
  | 'needs_information'
  | 'owned';

const EVENT_KINDS = new Set<Finding['kind']>(['deviation', 'intervention']);

function documentIndex(documents: readonly CaseDocument[]): Map<string, number> {
  return new Map(documents.map((document, index) => [document.doc_id, index]));
}

function findingPosition(
  finding: Finding,
  indexes: ReadonlyMap<string, number>,
): [number, number] {
  let best: [number, number] = [Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER];
  for (const span of finding.evidence) {
    const index = indexes.get(span.doc_id);
    if (index === undefined) continue;
    const start = span.char_start ?? 0;
    if (index < best[0] || (index === best[0] && start < best[1])) {
      best = [index, start];
    }
  }
  if (best[0] === Number.MAX_SAFE_INTEGER) {
    return [Number.MAX_SAFE_INTEGER, finding.day_offset ?? Number.MAX_SAFE_INTEGER];
  }
  return best;
}

function eventPosition(
  event: ReviewEvent,
  indexes: ReadonlyMap<string, number>,
): [number, number] {
  return event.findings.reduce<[number, number]>(
    (best, finding) => {
      const current = findingPosition(finding, indexes);
      return current[0] < best[0] || (current[0] === best[0] && current[1] < best[1])
        ? current
        : best;
    },
    [Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER],
  );
}

export function orderFindingsByDocument(
  findings: readonly Finding[],
  documents: readonly CaseDocument[],
): Finding[] {
  const indexes = documentIndex(documents);
  return [...findings].sort((a, b) => {
    const [aDocument, aStart] = findingPosition(a, indexes);
    const [bDocument, bStart] = findingPosition(b, indexes);
    return (
      aDocument - bDocument ||
      aStart - bStart ||
      a.finding_id.localeCompare(b.finding_id, 'cs')
    );
  });
}

/** Group findings into events. The backend grouping wins; a final case groups client-side. */
export function groupFindingsIntoEvents(
  findings: readonly Finding[],
  persisted: readonly ComplicationEvent[],
  documents: readonly CaseDocument[],
): ReviewEvent[] {
  const byId = new Map(findings.map((finding) => [finding.finding_id, finding]));
  const indexes = documentIndex(documents);

  if (persisted.length > 0) {
    return persisted
      .map((event) => ({
        event_id: event.event_id,
        finding_ids: event.finding_ids,
        assessment: event.assessment,
        findings: event.finding_ids
          .map((findingId) => byId.get(findingId))
          .filter((finding): finding is Finding => finding !== undefined),
      }))
      .sort((a, b) => {
        const [aDocument, aStart] = eventPosition(a, indexes);
        const [bDocument, bStart] = eventPosition(b, indexes);
        return aDocument - bDocument || aStart - bStart || a.event_id.localeCompare(b.event_id, 'cs');
      });
  }

  const eventFindings = findings.filter((finding) => EVENT_KINDS.has(finding.kind));
  const parent = new Map(eventFindings.map((finding) => [finding.finding_id, finding.finding_id]));

  function root(id: string): string {
    let current = id;
    while (parent.get(current) !== current) {
      const next = parent.get(current) ?? current;
      parent.set(current, parent.get(next) ?? next);
      current = next;
    }
    return current;
  }

  function union(a: string, b: string) {
    const rootA = root(a);
    const rootB = root(b);
    if (rootA !== rootB) parent.set(rootB, rootA);
  }

  for (const finding of eventFindings) {
    for (const target of finding.target_finding_ids) {
      if (parent.has(target)) union(finding.finding_id, target);
    }
  }

  const components = new Map<string, string[]>();
  for (const finding of eventFindings) {
    const key = root(finding.finding_id);
    const ids = components.get(key) ?? [];
    ids.push(finding.finding_id);
    components.set(key, ids);
  }

  const grouped = [...components.values()]
    .map((ids) => {
      const sorted = [...ids].sort((a, b) => a.localeCompare(b, 'cs'));
      return {
        event_id: '',
        finding_ids: sorted,
        assessment: null,
        findings: sorted
          .map((findingId) => byId.get(findingId))
          .filter((finding): finding is Finding => finding !== undefined),
      };
    })
    .sort((a, b) => {
      const [aDocument, aStart] = eventPosition(a, indexes);
      const [bDocument, bStart] = eventPosition(b, indexes);
      return aDocument - bDocument || aStart - bStart;
    });

  return grouped.map((event, index) => ({ ...event, event_id: `E${index + 1}` }));
}

export function eventGrade(
  event: ReviewEvent,
  draft: ReviewDraft | undefined,
): Grade | null {
  return draft?.grade ?? event.assessment?.grade ?? null;
}

export function reviewedCaseGrade(
  events: readonly ReviewEvent[],
  reviews: Record<string, ReviewDraft>,
): Grade | null {
  let best: Grade | null = null;
  for (const event of events) {
    const grade = eventGrade(event, reviews[event.event_id]);
    if (grade === null) continue;
    if (best === null || GRADES.indexOf(grade) > GRADES.indexOf(best)) best = grade;
  }
  return best;
}

export function eventNeedsReview(event: ReviewEvent): boolean {
  if (!event.assessment) return false;
  return (
    event.assessment.grade === null ||
    event.assessment.candidate_grades.length > 1 ||
    event.assessment.missing_information.length > 0
  );
}

export function openEvents(events: readonly ReviewEvent[]): ReviewEvent[] {
  return events.filter(eventNeedsReview);
}

export function reviewState(
  event: ReviewEvent,
  draft: ReviewDraft | undefined,
): ReviewState {
  if (!event.assessment) return 'owned';
  if (draft?.decision && isReviewComplete(draft)) return draft.decision;
  return eventNeedsReview(event) ? 'open' : 'clear';
}

export function initialReviewDrafts(
  assessment: QualityAssessment,
): Record<string, ReviewDraft> {
  return Object.fromEntries(
    assessment.event_reviews.map((review) => [
      review.event_id,
      {
        decision: review.decision,
        ...(review.grade ? { grade: review.grade } : {}),
        comment: review.comment,
      },
    ]),
  );
}

export function isReviewComplete(draft: ReviewDraft | undefined): boolean {
  if (!draft?.decision) return false;
  if (draft.decision === 'confirmed') return true;
  return draft.comment.trim().length > 0;
}

export function unresolvedEvents(
  events: readonly ReviewEvent[],
  drafts: Record<string, ReviewDraft>,
): ReviewEvent[] {
  return openEvents(events).filter((event) => !isReviewComplete(drafts[event.event_id]));
}

export function reviewedEventCount(
  events: readonly ReviewEvent[],
  drafts: Record<string, ReviewDraft>,
): number {
  return openEvents(events).length - unresolvedEvents(events, drafts).length;
}

export function buildEventReviewInputs(
  events: readonly ReviewEvent[],
  drafts: Record<string, ReviewDraft>,
): EventReviewInput[] {
  return events
    .filter((event) => event.assessment !== null)
    .map((event) => ({ event, draft: drafts[event.event_id] }))
    .filter(
      (
        entry,
      ): entry is { event: ReviewEvent; draft: ReviewDraft & { decision: ReviewDecision } } =>
        entry.draft?.decision !== undefined,
    )
    .map(({ event, draft }) => ({
      event_id: event.event_id,
      decision: draft.decision,
      ...(draft.decision === 'confirmed' && draft.grade ? { grade: draft.grade } : {}),
      comment: draft.comment.trim(),
    }));
}

export function eventForFinding(
  events: readonly ReviewEvent[],
  findingId: string,
): ReviewEvent | undefined {
  return events.find((event) => event.finding_ids.includes(findingId));
}
