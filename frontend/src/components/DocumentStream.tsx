import type { CaseDocument, Finding } from '../api/types';
import {
  formatDateForDay,
  formatDayOffsetsWithDates,
  type DateAnchor,
} from '../domain/dates';
import { buildEvidenceLayout, type EvidenceSegment } from '../domain/evidence';
import { documentTypeLabel } from '../domain/labels';
import { isReviewComplete, type ReviewDraft } from '../domain/review';

type EvidenceState =
  | 'open'
  | 'clear'
  | 'confirmed'
  | 'dismissed'
  | 'needs_information';

function evidenceState(
  segment: EvidenceSegment,
  findingsById: ReadonlyMap<string, Finding>,
  reviews: Readonly<Record<string, ReviewDraft>>,
): EvidenceState {
  const reviewed = segment.findingIds
    .map((findingId) => ({ finding: findingsById.get(findingId), draft: reviews[findingId] }))
    .filter(({ finding, draft }) => finding?.triage === 'yellow' || draft?.decision !== undefined);

  if (
    reviewed.some(
      ({ finding, draft }) =>
        (finding?.triage === 'yellow' || draft?.decision !== undefined) &&
        !isReviewComplete(draft),
    )
  ) {
    return 'open';
  }
  if (reviewed.some(({ draft }) => draft?.decision === 'needs_information')) {
    return 'needs_information';
  }
  if (reviewed.some(({ draft }) => draft?.decision === 'confirmed')) {
    return 'confirmed';
  }
  if (reviewed.length > 0 && reviewed.every(({ draft }) => draft?.decision === 'dismissed')) {
    return 'dismissed';
  }
  return 'clear';
}

function preferredFindingId(
  findingIds: readonly string[],
  findingsById: ReadonlyMap<string, Finding>,
  reviews: Readonly<Record<string, ReviewDraft>>,
): string {
  const pending = findingIds.find((findingId) => {
    const finding = findingsById.get(findingId);
    return finding?.triage === 'yellow' && !isReviewComplete(reviews[findingId]);
  });
  return pending ?? findingIds[0] ?? '';
}

interface DocumentStreamProps {
  documents: readonly CaseDocument[];
  findings: readonly Finding[];
  anchor: DateAnchor | null;
  activeFindingIds: readonly string[];
  reviews: Readonly<Record<string, ReviewDraft>>;
  onOpenFinding: (findingId: string) => void;
}

export function DocumentStream({
  documents,
  findings,
  anchor,
  activeFindingIds,
  reviews,
  onOpenFinding,
}: DocumentStreamProps) {
  const findingsById = new Map(findings.map((finding) => [finding.finding_id, finding]));

  return (
    <section className="case-document" aria-label="Klinická dokumentace případu">
      {documents.map((document) => (
        <DocumentSection
          key={document.doc_id}
          document={document}
          findings={findings}
          findingsById={findingsById}
          anchor={anchor}
          activeFindingIds={activeFindingIds}
          reviews={reviews}
          onOpenFinding={onOpenFinding}
        />
      ))}
    </section>
  );
}

function DocumentSection({
  document,
  findings,
  findingsById,
  anchor,
  activeFindingIds,
  reviews,
  onOpenFinding,
}: {
  document: CaseDocument;
  findings: readonly Finding[];
  findingsById: ReadonlyMap<string, Finding>;
  anchor: DateAnchor | null;
  activeFindingIds: readonly string[];
  reviews: Readonly<Record<string, ReviewDraft>>;
  onOpenFinding: (findingId: string) => void;
}) {
  const displayContent = formatDayOffsetsWithDates(document.content, anchor);
  const displayFindings = findings.map((finding) => ({
    ...finding,
    evidence: finding.evidence.map((span) => ({
      ...span,
      text: formatDayOffsetsWithDates(span.text, anchor),
      char_start: null,
      char_end: null,
    })),
  }));
  const layout = buildEvidenceLayout(displayContent, displayFindings);
  let cursor = 0;

  return (
    <section
      id={`doc-${document.doc_id}`}
      className="case-doc case-page"
      aria-labelledby={`doc-title-${document.doc_id}`}
    >
      <h3 id={`doc-title-${document.doc_id}`} className="case-doc__title">
        {documentTypeLabel(document.doc_type)}
      </h3>
      <p className="case-doc__meta">
        {formatDateForDay(document.day_offset, anchor)}
        {document.time_label ? `, ${document.time_label}` : ''}
      </p>

      {displayContent ? (
        <div className="case-doc__content">
          {layout.segments.length === 0 ? displayContent : null}
          {layout.segments.map((segment) => {
            const before = displayContent.slice(cursor, segment.start);
            const quote = displayContent.slice(segment.start, segment.end);
            cursor = segment.end;
            const active = segment.findingIds.some((id) => activeFindingIds.includes(id));
            return (
              <span key={`${segment.start}-${segment.end}`}>
                {before}
                <mark
                  className="evidence"
                  role="button"
                  tabIndex={0}
                  data-state={evidenceState(segment, findingsById, reviews)}
                  data-active={active || undefined}
                  data-finding-ids={segment.findingIds.join(' ')}
                  aria-expanded={active}
                  aria-controls="findings-rail"
                  onClick={() => {
                    if (window.getSelection()?.toString().trim()) return;
                    onOpenFinding(
                      preferredFindingId(segment.findingIds, findingsById, reviews),
                    );
                  }}
                  onKeyDown={(event) => {
                    if (event.key !== 'Enter' && event.key !== ' ') return;
                    event.preventDefault();
                    onOpenFinding(
                      preferredFindingId(segment.findingIds, findingsById, reviews),
                    );
                  }}
                >
                  <span className="sr-only">Zjištění: </span>
                  {quote}
                </mark>
              </span>
            );
          })}
          {layout.segments.length > 0 ? displayContent.slice(cursor) : null}
        </div>
      ) : (
        <p className="case-doc__empty">Bez textového obsahu.</p>
      )}
    </section>
  );
}
