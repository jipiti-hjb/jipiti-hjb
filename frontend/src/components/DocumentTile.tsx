import { getDocumentGrade, isDocumentResolved } from '../domain/scoring';
import type { ClinicalDocument } from '../types/domain';

interface DocumentTileProps {
  document: ClinicalDocument;
  onExpand: (docId: string) => void;
}

export function DocumentTile({ document: doc, onExpand }: DocumentTileProps) {
  const hasFindings = doc.findings.length > 0;
  const resolved = isDocumentResolved(doc);

  const chevron = (
    <svg
      className="kmr-chevron"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
    >
      <path d="M6 3.5L10.5 8L6 12.5" />
    </svg>
  );

  const dayText = `${doc.dayLabel}${doc.timeLabel ? `, ${doc.timeLabel}` : ''}`;

  if (hasFindings && resolved) {
    const grade = getDocumentGrade(doc);
    const firstSummary = doc.findings.find((f) => f.finalSummary)?.finalSummary ?? '';
    const titleLine = `${doc.docTitle}, ${doc.ward.toLowerCase()}${firstSummary ? ` (${firstSummary})` : ''}`;

    return (
      <button
        type="button"
        className="kmr-tile"
        id={`card_${doc.docId}`}
        onClick={() => onExpand(doc.docId)}
      >
        <div className="kmr-tile-left">
          {chevron}
          <span className="kmr-tile-day">{dayText}</span>
          <span className="kmr-tile-title">{titleLine}</span>
        </div>
        <div className="kmr-tile-right">
          <span className="kmr-tile-status">Vyřešeno</span>
          <span className="kmr-badge-grade">
            Clavien-Dindo <strong>{grade}</strong>
          </span>
        </div>
      </button>
    );
  }

  return (
    <button
      type="button"
      className="kmr-tile routine"
      id={`card_${doc.docId}`}
      onClick={() => onExpand(doc.docId)}
    >
      <div className="kmr-tile-left">
        {chevron}
        <span className="kmr-tile-day">{dayText}</span>
        <span className="kmr-tile-title">
          {doc.docTitle}, {doc.ward.toLowerCase()}
        </span>
      </div>
      <div className="kmr-tile-right">
        <span className="kmr-tile-status">Bez nálezu</span>
      </div>
    </button>
  );
}
