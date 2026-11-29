import type {
  CaseDocument,
  Finding,
  FindingReviewInput,
  QualityAssessment,
  ReviewDecision,
} from '../api/types';

export interface ReviewDraft {
  decision?: ReviewDecision;
  comment: string;
}

export function initialReviewDrafts(
  assessment: QualityAssessment,
): Record<string, ReviewDraft> {
  const contextIds = new Set(
    assessment.findings
      .filter((finding) => finding.kind === 'context')
      .map((finding) => finding.finding_id),
  );
  return Object.fromEntries(
    assessment.finding_reviews
      .filter((review) => !contextIds.has(review.finding_id))
      .map((review) => [
        review.finding_id,
        { decision: review.decision, comment: review.comment },
      ]),
  );
}

export function isReviewComplete(draft: ReviewDraft | undefined): boolean {
  if (!draft?.decision) return false;
  if (draft.decision === 'confirmed') return true;
  return draft.comment.trim().length > 0;
}

export function yellowFindings(findings: readonly Finding[]): Finding[] {
  return findings.filter(
    (finding) => finding.triage === 'yellow' && finding.kind !== 'context',
  );
}

export function unresolvedYellowFindings(
  findings: readonly Finding[],
  drafts: Record<string, ReviewDraft>,
): Finding[] {
  return yellowFindings(findings).filter((finding) => !isReviewComplete(drafts[finding.finding_id]));
}

export function reviewedYellowCount(
  findings: readonly Finding[],
  drafts: Record<string, ReviewDraft>,
): number {
  return yellowFindings(findings).length - unresolvedYellowFindings(findings, drafts).length;
}

export function buildFindingReviewInputs(
  drafts: Record<string, ReviewDraft>,
): FindingReviewInput[] {
  return Object.entries(drafts)
    .filter(([, draft]) => draft.decision !== undefined)
    .map(([findingId, draft]) => ({
      finding_id: findingId,
      decision: draft.decision as ReviewDecision,
      comment: draft.comment.trim(),
    }));
}

/** Order findings by their first evidence position; documents must be in reading order. */
export function orderFindingsByDocument(
  findings: readonly Finding[],
  documents: readonly CaseDocument[],
): Finding[] {
  const documentIndex = new Map(documents.map((document, index) => [document.doc_id, index]));

  const position = (finding: Finding): [number, number] => {
    let best: [number, number] = [Number.MAX_SAFE_INTEGER, Number.MAX_SAFE_INTEGER];
    for (const span of finding.evidence) {
      const index = documentIndex.get(span.doc_id);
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
  };

  return [...findings].sort((a, b) => {
    const [aDocument, aStart] = position(a);
    const [bDocument, bStart] = position(b);
    return (
      aDocument - bDocument ||
      aStart - bStart ||
      a.finding_id.localeCompare(b.finding_id, 'cs')
    );
  });
}
