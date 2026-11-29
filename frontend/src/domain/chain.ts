import type { Finding } from '../api/types';

export interface FindingTreeNode {
  finding: Finding;
  children: FindingTreeNode[];
}

/**
 * Turn the finding DAG into a forest for a vertical causal view.
 * A node with several parents is nested under the deepest one, so the main
 * chain stays readable.
 */
export function buildFindingForest(findings: readonly Finding[]): FindingTreeNode[] {
  const byId = new Map(findings.map((finding) => [finding.finding_id, finding]));
  const order = new Map(findings.map((finding, index) => [finding.finding_id, index]));
  const parents = new Map<string, Finding[]>();

  for (const finding of findings) {
    parents.set(
      finding.finding_id,
      finding.target_finding_ids
        .map((id) => byId.get(id))
        .filter((parent): parent is Finding => parent !== undefined),
    );
  }

  const depth = new Map<string, number>();
  function depthOf(id: string): number {
    const cached = depth.get(id);
    if (cached !== undefined) return cached;
    const value = (parents.get(id) ?? []).reduce(
      (max, parent) => Math.max(max, depthOf(parent.finding_id) + 1),
      0,
    );
    depth.set(id, value);
    return value;
  }

  const treeParent = new Map<string, string>();
  for (const finding of findings) {
    const candidates = parents.get(finding.finding_id) ?? [];
    if (candidates.length === 0) continue;
    const chosen = candidates.reduce((best, candidate) => {
      const candidateDepth = depthOf(candidate.finding_id);
      const bestDepth = depthOf(best.finding_id);
      if (candidateDepth !== bestDepth) return candidateDepth > bestDepth ? candidate : best;
      return (order.get(candidate.finding_id) ?? 0) < (order.get(best.finding_id) ?? 0)
        ? candidate
        : best;
    });
    treeParent.set(finding.finding_id, chosen.finding_id);
  }

  const nodes = new Map<string, FindingTreeNode>(
    findings.map((finding) => [finding.finding_id, { finding, children: [] }]),
  );

  for (const finding of findings) {
    const node = nodes.get(finding.finding_id);
    if (!node) continue;
    const parentId = treeParent.get(finding.finding_id);
    if (parentId !== undefined) nodes.get(parentId)?.children.push(node);
  }

  return findings
    .filter((finding) => !treeParent.has(finding.finding_id))
    .map((finding) => nodes.get(finding.finding_id))
    .filter((node): node is FindingTreeNode => node !== undefined);
}
