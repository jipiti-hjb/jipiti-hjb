import { useMemo } from 'react';
import { splitDocumentSegments } from '../domain/scoring';
import type { ClavienDindoGrade, ClinicalDocument, DocumentFinding } from '../types/domain';
import { MarginColumn, type DocumentUiState } from './MarginCard';

interface ReportCardProps {
  document: ClinicalDocument;
  uiState: DocumentUiState;
  pulsing: boolean;
  hoveredFindingId: string | null;
  onHoverFinding: (docId: string, findingId: string | null) => void;
  onClickHighlight: (docId: string, finding: DocumentFinding) => void;
  onCollapse: (docId: string) => void;
  onApproveGreen: (docId: string, findingId: string) => void;
  onSelectOption: (docId: string, findingId: string, idx: number) => void;
  onConfirmOption: (docId: string, findingId: string) => void;
  onOpenManual: (docId: string, findingId: string) => void;
  onReopenFirst: (docId: string) => void;
  onPickManualGrade: (docId: string, findingId: string, grade: ClavienDindoGrade) => void;
  onChangeManualNote: (docId: string, findingId: string, note: string) => void;
  onSaveManual: (docId: string, findingId: string) => void;
  onCancelManual: (docId: string, findingId: string) => void;
  onJumpToDoc: (docId: string) => void;
}

function highlightCssClass(finding: DocumentFinding): 'red' | 'amber' | 'green' | 'resolved' {
  if (finding.resolved) return 'resolved';
  return finding.trafficLight === 'yellow' ? 'amber' : finding.trafficLight;
}

export function ReportCard({
  document: doc,
  uiState,
  pulsing,
  hoveredFindingId,
  onHoverFinding,
  onClickHighlight,
  onCollapse,
  onApproveGreen,
  onSelectOption,
  onConfirmOption,
  onOpenManual,
  onReopenFirst,
  onPickManualGrade,
  onChangeManualNote,
  onSaveManual,
  onCancelManual,
  onJumpToDoc,
}: ReportCardProps) {
  const { segments } = useMemo(
    () => splitDocumentSegments(doc.content, doc.findings),
    [doc.content, doc.findings],
  );

  return (
    <article className={`kmr-report-card${pulsing ? ' pulse' : ''}`} id={`card_${doc.docId}`}>
      <div className="kmr-paper-col">
        <div className="kmr-paper-head">
          <h2 className="kmr-paper-title">
            {doc.docTitle}, {doc.dayLabel}
          </h2>
          <div className="kmr-paper-meta">
            {doc.ward}
            {doc.timeLabel ? `, ${doc.timeLabel}` : ''}
          </div>
        </div>
        <div className="kmr-paper-body">
          {segments.map((segment) => {
            if (segment.type === 'text' || !segment.finding) {
              return <span key={`${doc.docId}_t_${segment.start}`}>{segment.text}</span>;
            }
            const finding = segment.finding;
            const tierCls = highlightCssClass(finding);
            const isActive = uiState.focusedFindingId === finding.id;
            const isHovered = hoveredFindingId === finding.id;

            return (
              <mark
                key={`${doc.docId}_h_${segment.start}_${finding.id}`}
                className={`kmr-hl ${tierCls}${isActive ? ' active-hl' : ''}${isHovered ? ' tl-hover' : ''}`}
                data-rec={doc.docId}
                data-ann={finding.id}
                data-tier={tierCls}
                role="button"
                tabIndex={0}
                title={finding.resolved ? 'Vyřešeno, kliknutím upravíte' : finding.tag}
                onMouseEnter={() => onHoverFinding(doc.docId, finding.id)}
                onMouseLeave={() => onHoverFinding(doc.docId, null)}
                onClick={() => onClickHighlight(doc.docId, finding)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    onClickHighlight(doc.docId, finding);
                  }
                }}
              >
                {segment.text}
              </mark>
            );
          })}
        </div>
      </div>

      <MarginColumn
        document={doc}
        uiState={uiState}
        hoveredFindingId={hoveredFindingId}
        onHoverFinding={onHoverFinding}
        onCollapse={onCollapse}
        onApproveGreen={onApproveGreen}
        onSelectOption={onSelectOption}
        onConfirmOption={onConfirmOption}
        onOpenManual={onOpenManual}
        onReopenFirst={onReopenFirst}
        onPickManualGrade={onPickManualGrade}
        onChangeManualNote={onChangeManualNote}
        onSaveManual={onSaveManual}
        onCancelManual={onCancelManual}
        onJumpToDoc={onJumpToDoc}
      />
    </article>
  );
}
