import {
  GRADE_ORDER,
  type CaseLevelCheck,
  type ClavienDindoGrade,
  type ClinicalDocument,
  type ComplicationEvent,
  type DocumentFinding,
  type EvidenceSpan,
} from '../types/domain';

export const CCI_WEIGHTS: Record<ClavienDindoGrade, number> = {
  '0': 0,
  I: 300,
  II: 1750,
  IIIa: 2750,
  IIIb: 4550,
  IVa: 7200,
  IVb: 8550,
  V: 10000,
};

export function gradeRank(grade: ClavienDindoGrade | null | undefined): number {
  if (!grade) return 0;
  const idx = GRADE_ORDER.indexOf(grade);
  return idx === -1 ? 0 : idx;
}

export function isDocumentResolved(doc: ClinicalDocument): boolean {
  return doc.findings.length > 0 && doc.findings.every((f) => f.resolved);
}

export function isDocumentUnresolved(doc: ClinicalDocument): boolean {
  return doc.findings.length > 0 && doc.findings.some((f) => !f.resolved);
}

export function getDocumentGrade(doc: ClinicalDocument): ClavienDindoGrade {
  let maxGrade: ClavienDindoGrade = '0';
  for (const finding of doc.findings) {
    if (finding.resolved && finding.finalGrade && gradeRank(finding.finalGrade) > gradeRank(maxGrade)) {
      maxGrade = finding.finalGrade;
    }
  }
  return maxGrade;
}

/**
 * Collapse causal cascades by eventId so multiple mentions of one evolving
 * ComplicationEvent across different ClinicalDocuments count once at peak grade.
 */
export function computeComplicationEvents(
  documents: readonly ClinicalDocument[],
  caseChecks: readonly CaseLevelCheck[] = [],
): ComplicationEvent[] {
  const eventsMap = new Map<string, ComplicationEvent>();
  let separateIdx = 1;

  for (const doc of documents) {
    for (const finding of doc.findings) {
      if (!finding.resolved || !finding.finalGrade || finding.finalGrade === '0') {
        continue;
      }
      const key = finding.forceSeparate
        ? `${finding.eventId}_sep_${separateIdx++}`
        : finding.eventId || finding.id;
      const existing = eventsMap.get(key);
      const label = finding.forceSeparate
        ? `${doc.dayLabel}, ${finding.finalSummary || finding.title}`
        : finding.eventLabel || `${doc.dayLabel}, ${finding.finalSummary || finding.title}`;

      if (!existing) {
        eventsMap.set(key, {
          eventId: key,
          label,
          grade: finding.finalGrade,
          days: [doc.dayLabel],
          summary: finding.finalSummary || finding.title,
        });
      } else {
        if (gradeRank(finding.finalGrade) > gradeRank(existing.grade)) {
          existing.grade = finding.finalGrade;
          existing.summary = finding.finalSummary || existing.summary;
        }
        if (!existing.days.includes(doc.dayLabel)) {
          existing.days.push(doc.dayLabel);
        }
      }
    }
  }

  for (const check of caseChecks) {
    if (!check.resolved || !check.finalGrade || check.finalGrade === '0') {
      continue;
    }
    if (check.separateEvent) {
      const key = `${check.id}_sep`;
      const dayLabel = check.links[0]?.label || 'Celopřípadová kontrola';
      eventsMap.set(key, {
        eventId: key,
        label: check.finalSummary || check.title,
        grade: check.finalGrade,
        days: [dayLabel],
        summary: check.finalSummary || check.title,
      });
    } else if (!eventsMap.has(check.eventId)) {
      const dayLabel = check.links[0]?.label || 'Celopřípadová kontrola';
      eventsMap.set(check.eventId, {
        eventId: check.eventId,
        label: check.eventLabel || check.finalSummary || check.title,
        grade: check.finalGrade,
        days: [dayLabel],
        summary: check.finalSummary || check.title,
      });
    } else {
      const existing = eventsMap.get(check.eventId)!;
      if (gradeRank(check.finalGrade) > gradeRank(existing.grade)) {
        existing.grade = check.finalGrade;
      }
    }
  }

  return [...eventsMap.values()];
}

/**
 * Slankamenac Comprehensive Complication Index (CCI):
 * CCI = min(100, sqrt(sum(w_i)) / 2), or 100.0 if grade V is present.
 */
export function computeCci(grades: readonly ClavienDindoGrade[]): number {
  if (grades.length === 0) return 0.0;
  let weightSum = 0;
  for (const grade of grades) {
    if (grade === 'V') return 100.0;
    weightSum += CCI_WEIGHTS[grade] ?? 0;
  }
  if (weightSum === 0) return 0.0;
  return Math.round(Math.min(100, Math.sqrt(weightSum) / 2) * 10) / 10;
}

export function computeOverallGradeAndCci(
  documents: readonly ClinicalDocument[],
  caseChecks: readonly CaseLevelCheck[] = [],
): { grade: ClavienDindoGrade; cci: number; events: ComplicationEvent[] } {
  const events = computeComplicationEvents(documents, caseChecks);
  if (events.length === 0) {
    return { grade: '0', cci: 0.0, events };
  }

  let maxGrade: ClavienDindoGrade = '0';
  for (const event of events) {
    if (event.grade === 'V') {
      return { grade: 'V', cci: 100.0, events };
    }
    if (gradeRank(event.grade) > gradeRank(maxGrade)) {
      maxGrade = event.grade;
    }
  }

  const cciValue = computeCci(events.map((e) => e.grade));
  return { grade: maxGrade, cci: cciValue, events };
}

export function formatCci(value: number): string {
  return value.toFixed(1).replace('.', ',');
}

export interface TextSegment {
  type: 'text' | 'highlight';
  text: string;
  start: number;
  end: number;
  finding?: DocumentFinding;
}

export interface SplitDocumentResult {
  segments: TextSegment[];
  ungroundedSpans: Array<{ finding: DocumentFinding; span: EvidenceSpan }>;
}

/**
 * Split report prose safely by (charStart, charEnd) offsets with verbatim
 * text-match fallback when offsets are missing or out of bounds.
 * Overlapping spans are clipped/skipped safely without dropping report prose.
 */
export function splitDocumentSegments(
  content: string,
  findings: readonly DocumentFinding[],
): SplitDocumentResult {
  if (!findings.length) {
    return {
      segments: content ? [{ type: 'text', text: content, start: 0, end: content.length }] : [],
      ungroundedSpans: [],
    };
  }

  interface ResolvedSpan {
    start: number;
    end: number;
    finding: DocumentFinding;
  }

  const resolved: ResolvedSpan[] = [];
  const ungroundedSpans: Array<{ finding: DocumentFinding; span: EvidenceSpan }> = [];

  for (const finding of findings) {
    for (const span of finding.evidenceSpans) {
      let start: number | null = null;
      let end: number | null = null;

      if (
        span.charStart !== null &&
        span.charEnd !== null &&
        Number.isInteger(span.charStart) &&
        Number.isInteger(span.charEnd) &&
        span.charStart >= 0 &&
        span.charEnd > span.charStart &&
        span.charEnd <= content.length
      ) {
        start = span.charStart;
        end = span.charEnd;
      } else if (span.text) {
        const idx = content.indexOf(span.text);
        if (idx !== -1) {
          start = idx;
          end = idx + span.text.length;
        }
      }

      if (start !== null && end !== null) {
        resolved.push({ start, end, finding });
      } else {
        ungroundedSpans.push({ finding, span });
      }
    }
  }

  // Sort by start offset ascending, then wider span first for deterministic tie-breaking
  resolved.sort((a, b) => a.start - b.start || b.end - a.end);

  const segments: TextSegment[] = [];
  let cursor = 0;

  for (const item of resolved) {
    if (item.end <= cursor) {
      // Completely covered by an earlier highlight
      continue;
    }
    const effectiveStart = Math.max(item.start, cursor);
    if (effectiveStart > cursor) {
      segments.push({
        type: 'text',
        text: content.slice(cursor, effectiveStart),
        start: cursor,
        end: effectiveStart,
      });
    }
    segments.push({
      type: 'highlight',
      text: content.slice(effectiveStart, item.end),
      start: effectiveStart,
      end: item.end,
      finding: item.finding,
    });
    cursor = item.end;
  }

  if (cursor < content.length) {
    segments.push({
      type: 'text',
      text: content.slice(cursor),
      start: cursor,
      end: content.length,
    });
  }

  return { segments, ungroundedSpans };
}

export function formatDayLabel(dayOffset: number): string {
  if (dayOffset > 0) return `Den +${dayOffset}`;
  if (dayOffset === 0) return 'Den +0';
  return `Den ${dayOffset}`;
}

export function formatShortDay(dayOffset: number): string {
  if (dayOffset > 0) return `D+${dayOffset}`;
  if (dayOffset === 0) return 'D+0';
  return `D${dayOffset}`;
}
