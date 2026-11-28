import type { AssessmentStatus } from '../types/domain';

interface FloatingGateBarProps {
  unresolvedCount: number;
  assessmentStatus: AssessmentStatus;
  onJumpNext: () => void;
  onOpenSignOff: () => void;
}

function unresolvedLabel(count: number): string {
  if (count === 1) return 'nevyřešená položka';
  if (count < 5) return 'nevyřešené položky';
  return 'nevyřešených položek';
}

export function FloatingGateBar({
  unresolvedCount,
  assessmentStatus,
  onJumpNext,
  onOpenSignOff,
}: FloatingGateBarProps) {
  if (unresolvedCount > 0) {
    return (
      <div className="kmr-floating-wrap" id="floatingWrap">
        <button
          type="button"
          className="kmr-floating-bar blocked"
          id="floatingBtn"
          onClick={onJumpNext}
        >
          <span>
            {unresolvedCount} {unresolvedLabel(unresolvedCount)}
          </span>
          <span className="kmr-bar-sep" aria-hidden="true" />
          <span className="kmr-bar-cta">Přejít na další</span>
        </button>
      </div>
    );
  }

  return (
    <div className="kmr-floating-wrap" id="floatingWrap">
      <button
        type="button"
        className="kmr-floating-bar ready"
        id="floatingBtn"
        onClick={onOpenSignOff}
      >
        {assessmentStatus === 'preliminary' ? 'Dokončit klasifikaci' : 'Uložit revizi (amended)'}
      </button>
    </div>
  );
}
