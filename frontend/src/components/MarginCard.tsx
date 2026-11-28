import { GovButton } from '@gov-design-system-ce/react';
import {
  GRADE_ORDER,
  type ClavienDindoGrade,
  type ClinicalDocument,
  type DocumentFinding,
} from '../types/domain';
import { getDocumentGrade, isDocumentResolved } from '../domain/scoring';

export interface DocumentUiState {
  expanded: boolean;
  editingFindingId: string | null;
  selectedOptIdx: Record<string, number>;
  manualGrade: Record<string, ClavienDindoGrade>;
  manualNote: Record<string, string>;
  focusedFindingId: string | null;
}

interface MarginCardProps {
  document: ClinicalDocument;
  uiState: DocumentUiState;
  hoveredFindingId: string | null;
  onHoverFinding: (docId: string, findingId: string | null) => void;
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

function tierToCss(finding: DocumentFinding): 'red' | 'amber' | 'green' | 'resolved' {
  if (finding.resolved) return 'resolved';
  return finding.trafficLight === 'yellow' ? 'amber' : finding.trafficLight;
}

function tagTierToCss(light: DocumentFinding['trafficLight']): 'red' | 'amber' | 'green' {
  return light === 'yellow' ? 'amber' : light;
}

export function MarginColumn({
  document: doc,
  uiState,
  hoveredFindingId,
  onHoverFinding,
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
}: MarginCardProps) {
  const hasFindings = doc.findings.length > 0;
  const allResolved = isDocumentResolved(doc);

  return (
    <aside className="kmr-margin-col" aria-label={`Revize dokumentu ${doc.docTitle}`}>
      {(!hasFindings || allResolved) && (
        <div className="kmr-margin-top-bar">
          <button type="button" className="kmr-link-btn" onClick={() => onCollapse(doc.docId)}>
            Sbalit
          </button>
        </div>
      )}

      {!hasFindings && (
        <div className="kmr-resolved-panel">
          <div className="kmr-res-label">Bez nálezu</div>
          <div className="kmr-res-note">Model v této zprávě nezachytil pooperační komplikaci.</div>
        </div>
      )}

      {hasFindings && allResolved && !uiState.editingFindingId && (
        <div className="kmr-resolved-panel">
          <div>
            <div className="kmr-res-label">Clavien-Dindo</div>
            <div className="kmr-res-grade">{getDocumentGrade(doc)}</div>
          </div>
          <div className="kmr-res-divider" />
          <div className="kmr-res-summaries">
            {doc.findings.map((f) => (
              <div key={f.id} className="kmr-res-note">
                {f.finalSummary || f.title}
              </div>
            ))}
          </div>
          <GovButton
            type="outlined"
            color="primary"
            size="m"
            expanded
            nativeType="button"
            className="kmr-btn kmr-full-btn"
            onClick={() => onReopenFirst(doc.docId)}
          >
            Upravit rozhodnutí
          </GovButton>
        </div>
      )}

      {hasFindings &&
        (!allResolved || uiState.editingFindingId) &&
        doc.findings
          .filter((f) => !f.resolved || uiState.editingFindingId === f.id)
          .map((finding) => {
            const isEditingManual =
              uiState.editingFindingId === finding.id && uiState.manualGrade[finding.id] !== undefined;
            const isFocused = uiState.focusedFindingId === finding.id;
            const isHovered = hoveredFindingId === finding.id;
            const dataTier = tierToCss(finding);
            const tagCss = tagTierToCss(finding.trafficLight);

            const cardClass = `kmr-mcard${isFocused ? ' focused' : ''}${isHovered ? ' tl-hover' : ''}`;

            const metaRow = (
              <div className="kmr-mcard-meta-row">
                <span className={`kmr-mtag ${tagCss}`}>{finding.tag}</span>
                {finding.eventLabel && <span className="kmr-event-ref">{finding.eventLabel}</span>}
              </div>
            );

            if (isEditingManual) {
              const currentGrade = uiState.manualGrade[finding.id];
              const currentNote =
                uiState.manualNote[finding.id] ??
                finding.finalSummary ??
                finding.proposedSummary ??
                finding.title;

              return (
                <div
                  key={finding.id}
                  className={cardClass}
                  data-tier={dataTier}
                  data-ann={finding.id}
                  onMouseEnter={() => onHoverFinding(doc.docId, finding.id)}
                  onMouseLeave={() => onHoverFinding(doc.docId, null)}
                >
                  {metaRow}
                  <div className="kmr-mcard-title">Ruční určení stupně Clavien-Dindo</div>
                  <div className="kmr-grade-grid" role="group" aria-label="Stupeň Clavien-Dindo">
                    {GRADE_ORDER.map((grade) => (
                      <button
                        key={grade}
                        type="button"
                        className={`kmr-grade-chip${currentGrade === grade ? ' active' : ''}`}
                        aria-pressed={currentGrade === grade}
                        onClick={() => onPickManualGrade(doc.docId, finding.id, grade)}
                      >
                        {grade}
                      </button>
                    ))}
                  </div>
                  <input
                    type="text"
                    className="kmr-edit-input"
                    aria-label="Poznámka k rozhodnutí"
                    value={currentNote}
                    placeholder="Poznámka"
                    onChange={(e) => onChangeManualNote(doc.docId, finding.id, e.target.value)}
                  />
                  <div className="kmr-btn-row">
                    <GovButton
                      type="solid"
                      color="primary"
                      size="m"
                      nativeType="button"
                      className="kmr-btn"
                      onClick={() => onSaveManual(doc.docId, finding.id)}
                    >
                      Uložit
                    </GovButton>
                    <GovButton
                      type="base"
                      color="primary"
                      size="m"
                      nativeType="button"
                      className="kmr-btn"
                      onClick={() => onCancelManual(doc.docId, finding.id)}
                    >
                      Zrušit
                    </GovButton>
                  </div>
                </div>
              );
            }

            if (finding.trafficLight === 'green') {
              return (
                <div
                  key={finding.id}
                  className={cardClass}
                  data-tier={dataTier}
                  data-ann={finding.id}
                  onMouseEnter={() => onHoverFinding(doc.docId, finding.id)}
                  onMouseLeave={() => onHoverFinding(doc.docId, null)}
                >
                  {metaRow}
                  <div className="kmr-mcard-title">{finding.title}</div>
                  {finding.footnote && <div className="kmr-mcard-footnote">{finding.footnote}</div>}
                  <div className="kmr-btn-row equal">
                    <GovButton
                      type="solid"
                      color="primary"
                      size="m"
                      expanded
                      nativeType="button"
                      className="kmr-btn"
                      onClick={() => onApproveGreen(doc.docId, finding.id)}
                    >
                      Schválit
                    </GovButton>
                    <GovButton
                      type="outlined"
                      color="primary"
                      size="m"
                      expanded
                      nativeType="button"
                      className="kmr-btn"
                      onClick={() => onOpenManual(doc.docId, finding.id)}
                    >
                      Upravit
                    </GovButton>
                  </div>
                </div>
              );
            }

            const selectedIdx = uiState.selectedOptIdx[finding.id];
            const options = finding.options ?? [];
            const canConfirm = selectedIdx !== undefined && selectedIdx < options.length;

            return (
              <div
                key={finding.id}
                className={cardClass}
                data-tier={dataTier}
                data-ann={finding.id}
                onMouseEnter={() => onHoverFinding(doc.docId, finding.id)}
                onMouseLeave={() => onHoverFinding(doc.docId, null)}
              >
                {metaRow}
                <div className="kmr-mcard-title">{finding.title}</div>
                {finding.footnote && <div className="kmr-mcard-footnote">{finding.footnote}</div>}
                {finding.relatedDocId && finding.relatedDocLabel && (
                  <button
                    type="button"
                    className="kmr-doc-jump-link"
                    style={{ alignSelf: 'flex-start' }}
                    onClick={() => onJumpToDoc(finding.relatedDocId!)}
                  >
                    {finding.relatedDocLabel}
                  </button>
                )}
                {options.length > 0 && (
                  <div className="kmr-opt-list" role="radiogroup" aria-label={finding.title}>
                    {options.map((opt, idx) => {
                      const isSelected = selectedIdx === idx;
                      return (
                        <button
                          key={`${finding.id}_opt_${idx}`}
                          type="button"
                          role="radio"
                          aria-checked={isSelected}
                          className={`kmr-opt-row${isSelected ? ' selected' : ''}`}
                          onClick={() => onSelectOption(doc.docId, finding.id, idx)}
                        >
                          <span className="kmr-opt-left">
                            <span className="kmr-radio-dot" aria-hidden="true" />
                            <span>{opt.label}</span>
                          </span>
                          {opt.grade !== null && <span className="kmr-opt-grade">{opt.grade}</span>}
                        </button>
                      );
                    })}
                  </div>
                )}
                <div className="kmr-btn-row">
                  <GovButton
                    type={canConfirm ? 'solid' : 'outlined'}
                    color="primary"
                    size="m"
                    nativeType="button"
                    disabled={!canConfirm}
                    className="kmr-btn"
                    onClick={() => onConfirmOption(doc.docId, finding.id)}
                  >
                    Potvrdit
                  </GovButton>
                  <GovButton
                    type="base"
                    color="primary"
                    size="m"
                    nativeType="button"
                    className="kmr-btn"
                    onClick={() => onOpenManual(doc.docId, finding.id)}
                  >
                    Upravit
                  </GovButton>
                </div>
              </div>
            );
          })}
    </aside>
  );
}
