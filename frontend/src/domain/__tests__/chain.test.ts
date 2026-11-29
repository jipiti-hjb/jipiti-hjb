import { describe, expect, it } from 'vitest';
import type { Finding } from '../../api/types';
import { buildFindingForest, type FindingTreeNode } from '../chain';

function finding(id: string, kind: Finding['kind'] = 'deviation', targets: string[] = []): Finding {
  return {
    finding_id: id,
    kind,
    content: `Obsah ${id}`,
    why: '',
    day_offset: 0,
    evidence: [],
    target_finding_ids: targets,
  };
}

function byId(nodes: readonly FindingTreeNode[], id: string): FindingTreeNode | undefined {
  for (const node of nodes) {
    if (node.finding.finding_id === id) return node;
    const nested = byId(node.children, id);
    if (nested) return nested;
  }
  return undefined;
}

describe('buildFindingForest', () => {
  it('nests a finding under the finding it references', () => {
    const forest = buildFindingForest([
      finding('F1'),
      finding('F2', 'deviation', ['F1']),
      finding('F3', 'intervention', ['F2']),
    ]);

    expect(forest.map((node) => node.finding.finding_id)).toEqual(['F1']);
    expect(byId(forest, 'F1')?.children.map((node) => node.finding.finding_id)).toEqual(['F2']);
    expect(byId(forest, 'F2')?.children.map((node) => node.finding.finding_id)).toEqual(['F3']);
  });

  it('nests a multi-parent finding under the deepest parent', () => {
    const forest = buildFindingForest([
      finding('F1'),
      finding('F2', 'deviation', ['F1']),
      finding('F3', 'intervention', ['F2']),
      finding('F4', 'deviation', ['F2']),
      finding('F5', 'deviation', ['F4']),
      finding('F7', 'deviation', ['F4', 'F5']),
    ]);

    expect(byId(forest, 'F5')?.children.map((node) => node.finding.finding_id)).toContain('F7');
    expect(byId(forest, 'F4')?.children.map((node) => node.finding.finding_id)).not.toContain('F7');
  });

  it('treats a finding with a target outside the set as a root', () => {
    const forest = buildFindingForest([finding('F1', 'deviation', ['MISSING'])]);

    expect(forest.map((node) => node.finding.finding_id)).toEqual(['F1']);
  });

  it('keeps independent findings as separate roots in input order', () => {
    const forest = buildFindingForest([finding('F1'), finding('F2'), finding('F3')]);

    expect(forest.map((node) => node.finding.finding_id)).toEqual(['F1', 'F2', 'F3']);
  });
});
