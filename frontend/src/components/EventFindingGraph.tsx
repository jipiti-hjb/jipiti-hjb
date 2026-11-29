import { useEffect, useRef } from 'react';
import type { Finding } from '../api/types';
import { buildFindingForest, type FindingTreeNode } from '../domain/chain';
import { formatDayOffsetsWithDates, type DateAnchor } from '../domain/dates';
import { kindLabel } from '../domain/labels';

interface EventFindingGraphProps {
  findings: readonly Finding[];
  anchor: DateAnchor | null;
  activeFindingId: string | null;
  onSelectFinding: (findingId: string) => void;
}

export function EventFindingGraph({
  findings,
  anchor,
  activeFindingId,
  onSelectFinding,
}: EventFindingGraphProps) {
  const forest = buildFindingForest(findings);

  return (
    <ul className="finding-graph">
      {forest.map((node) => (
        <FindingGraphItem
          key={node.finding.finding_id}
          node={node}
          anchor={anchor}
          activeFindingId={activeFindingId}
          onSelectFinding={onSelectFinding}
        />
      ))}
    </ul>
  );
}

function FindingGraphItem({
  node,
  anchor,
  activeFindingId,
  onSelectFinding,
}: {
  node: FindingTreeNode;
  anchor: DateAnchor | null;
  activeFindingId: string | null;
  onSelectFinding: (findingId: string) => void;
}) {
  const { finding, children } = node;
  const nodeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (finding.finding_id !== activeFindingId) return;
    nodeRef.current?.scrollIntoView({
      block: 'nearest',
      behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches
        ? 'auto'
        : 'smooth',
    });
  }, [activeFindingId, finding.finding_id]);

  return (
    <li className="finding-graph__item">
      <button
        ref={nodeRef}
        type="button"
        className="finding-graph__node"
        data-kind={finding.kind}
        data-active={finding.finding_id === activeFindingId ? true : undefined}
        onClick={() => onSelectFinding(finding.finding_id)}
      >
        <span className="finding-graph__kind">{kindLabel(finding.kind)}</span>
        <span className="finding-graph__text">
          {formatDayOffsetsWithDates(finding.content, anchor)}
        </span>
      </button>

      {children.length > 0 ? (
        <ul className="finding-graph__children">
          {children.map((child) => (
            <FindingGraphItem
              key={child.finding.finding_id}
              node={child}
              anchor={anchor}
              activeFindingId={activeFindingId}
              onSelectFinding={onSelectFinding}
            />
          ))}
        </ul>
      ) : null}
    </li>
  );
}
