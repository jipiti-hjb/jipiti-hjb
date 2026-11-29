import type { CaseDocument, Finding } from '../api/types';
import {
  formatDateForDay,
  formatDayOffsetsWithDates,
  type DateAnchor,
} from '../domain/dates';
import { buildEvidenceLayout, type EvidenceSegment } from '../domain/evidence';
import { documentTypeLabel } from '../domain/labels';
import type { ReviewState } from '../domain/review';

type EvidenceState =
  | 'open'
  | 'clear'
  | 'confirmed'
  | 'dismissed'
  | 'needs_information';

const STATE_PRIORITY: readonly EvidenceState[] = [
  'open',
  'needs_information',
  'confirmed',
  'dismissed',
];

function evidenceState(
  segment: EvidenceSegment,
  findingStates: ReadonlyMap<string, ReviewState>,
): EvidenceState {
  const states = segment.findingIds
    .map((findingId) => findingStates.get(findingId))
    .filter((state): state is ReviewState => state !== undefined);

  if (states.length === 0) return 'clear';
  return STATE_PRIORITY.find((state) => states.includes(state)) ?? 'clear';
}

interface DocumentStreamProps {
  documents: readonly CaseDocument[];
  findings: readonly Finding[];
  anchor: DateAnchor | null;
  activeFindingIds: readonly string[];
  findingStates: ReadonlyMap<string, ReviewState>;
  onOpenFinding: (findingId: string) => void;
}

export function DocumentStream({
  documents,
  findings,
  anchor,
  activeFindingIds,
  findingStates,
  onOpenFinding,
}: DocumentStreamProps) {
  return (
    <section className="case-document" aria-label="Klinická dokumentace případu">
      {documents.map((document) => (
        <DocumentSection
          key={document.doc_id}
          document={document}
          findings={findings}
          anchor={anchor}
          activeFindingIds={activeFindingIds}
          findingStates={findingStates}
          onOpenFinding={onOpenFinding}
        />
      ))}
    </section>
  );
}

function DocumentSection({
  document,
  findings,
  anchor,
  activeFindingIds,
  findingStates,
  onOpenFinding,
}: {
  document: CaseDocument;
  findings: readonly Finding[];
  anchor: DateAnchor | null;
  activeFindingIds: readonly string[];
  findingStates: ReadonlyMap<string, ReviewState>;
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
                  data-state={evidenceState(segment, findingStates)}
                  data-active={active || undefined}
                  data-finding-ids={segment.findingIds.join(' ')}
                  aria-expanded={active}
                  aria-controls="findings-rail"
                  onClick={() => {
                    if (window.getSelection()?.toString().trim()) return;
                    onOpenFinding(segment.findingIds[0] ?? '');
                  }}
                  onKeyDown={(event) => {
                    if (event.key !== 'Enter' && event.key !== ' ') return;
                    event.preventDefault();
                    onOpenFinding(segment.findingIds[0] ?? '');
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
