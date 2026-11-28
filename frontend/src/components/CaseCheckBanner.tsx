import { GovButton } from '@gov-design-system-ce/react';
import type { CaseLevelCheck } from '../types/domain';

interface CaseCheckBannerProps {
  check: CaseLevelCheck;
  selectedOptIdx: number;
  pulsing: boolean;
  onSelectOption: (checkId: string, idx: number) => void;
  onConfirm: (checkId: string) => void;
  onReopen: (checkId: string) => void;
  onJumpToDoc: (docId: string) => void;
}

function tierToCss(light: CaseLevelCheck['trafficLight']): 'red' | 'amber' | 'green' {
  return light === 'yellow' ? 'amber' : light;
}

export function CaseCheckBanner({
  check,
  selectedOptIdx,
  pulsing,
  onSelectOption,
  onConfirm,
  onReopen,
  onJumpToDoc,
}: CaseCheckBannerProps) {
  if (check.resolved) {
    return (
      <button
        type="button"
        className="kmr-tile"
        id={`check_${check.id}`}
        onClick={() => onReopen(check.id)}
      >
        <div className="kmr-tile-left">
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
          <span className="kmr-tile-day">Mezidokumentová kontrola</span>
          <span className="kmr-tile-title">{check.finalSummary || check.title}</span>
        </div>
        <div className="kmr-tile-right">
          <span className="kmr-tile-status">Vyřešeno</span>
        </div>
      </button>
    );
  }

  const cssTier = tierToCss(check.trafficLight);

  return (
    <section
      className={`kmr-case-check-card${pulsing ? ' pulse' : ''}`}
      id={`check_${check.id}`}
      aria-label={check.tag}
    >
      <div className="kmr-case-check-top">
        <div className="kmr-mcard-meta-row">
          <span className={`kmr-mtag ${cssTier}`}>{check.tag}</span>
          {check.eventLabel && <span className="kmr-event-ref">{check.eventLabel}</span>}
        </div>
        {check.links.length > 0 && (
          <div className="kmr-case-check-links">
            {check.links.map((link) => (
              <button
                key={link.docId}
                type="button"
                className="kmr-doc-jump-link"
                onClick={() => onJumpToDoc(link.docId)}
              >
                {link.label}
              </button>
            ))}
          </div>
        )}
      </div>

      <div className="kmr-mcard-title">{check.title}</div>

      <div className="kmr-opt-list" role="radiogroup" aria-label={check.title}>
        {check.options.map((option, idx) => {
          const isSelected = selectedOptIdx === idx;
          return (
            <button
              key={`${check.id}_opt_${idx}`}
              type="button"
              role="radio"
              aria-checked={isSelected}
              className={`kmr-opt-row${isSelected ? ' selected' : ''}`}
              onClick={() => onSelectOption(check.id, idx)}
            >
              <span className="kmr-opt-left">
                <span className="kmr-radio-dot" aria-hidden="true" />
                <span>{option.label}</span>
              </span>
              {option.grade !== null && <span className="kmr-opt-grade">{option.grade}</span>}
            </button>
          );
        })}
      </div>

      <div className="kmr-btn-row">
        <GovButton
          type="solid"
          color="primary"
          size="m"
          nativeType="button"
          className="kmr-btn"
          onClick={() => onConfirm(check.id)}
        >
          Potvrdit
        </GovButton>
      </div>
    </section>
  );
}
