import type { EvidenceSpan, Finding, FindingTriage } from '../api/types';

export interface EvidenceSegment {
  start: number;
  end: number;
  findingIds: string[];
  triage: FindingTriage;
}

export interface EvidenceLayout {
  segments: EvidenceSegment[];
  ungroundedFindingIds: string[];
}

export function isEvidenceSpanGrounded(span: EvidenceSpan): boolean {
  return span.char_start !== null && span.char_end !== null && span.char_end > span.char_start;
}

interface CollectedSpan {
  start: number;
  end: number;
  findingId: string;
  triage: FindingTriage;
}

/**
 * Build non-overlapping highlight segments. API offsets are authoritative; a plain
 * text search is only a fallback for old records whose offsets drifted. A quote that
 * cannot be found is reported, never silently dropped.
 */
export function buildEvidenceLayout(
  content: string,
  findings: readonly Finding[],
): EvidenceLayout {
  const spans: CollectedSpan[] = [];
  const ungrounded = new Set<string>();

  for (const finding of findings) {
    for (const span of finding.evidence) {
      if (!span.text) continue;
      let start = span.char_start;
      let end = span.char_end;
      const grounded =
        start !== null &&
        end !== null &&
        end > start &&
        content.slice(start, end) === span.text;
      if (!grounded) {
        const fallback = content.indexOf(span.text);
        if (fallback < 0) {
          ungrounded.add(finding.finding_id);
          continue;
        }
        start = fallback;
        end = fallback + span.text.length;
      }
      spans.push({
        start: start as number,
        end: end as number,
        findingId: finding.finding_id,
        triage: finding.triage,
      });
    }
  }

  spans.sort((a, b) => a.start - b.start || a.end - b.end);
  const segments: EvidenceSegment[] = [];
  for (const span of spans) {
    const last = segments.at(-1);
    if (last && span.start < last.end) {
      last.end = Math.max(last.end, span.end);
      if (!last.findingIds.includes(span.findingId)) last.findingIds.push(span.findingId);
      if (span.triage === 'yellow') last.triage = 'yellow';
    } else {
      segments.push({
        start: span.start,
        end: span.end,
        findingIds: [span.findingId],
        triage: span.triage,
      });
    }
  }

  return { segments, ungroundedFindingIds: [...ungrounded] };
}
