import type { CaseDocument } from '../api/types';

const DAY_MS = 86_400_000;
const DATE_PREFIX = /^(\d{4})-(\d{2})-(\d{2})/;
const czechDate = new Intl.DateTimeFormat('cs-CZ', {
  day: 'numeric',
  month: 'numeric',
  year: 'numeric',
  timeZone: 'UTC',
});

export interface DateAnchor {
  day: number;
  date: Date;
}

export function compareDocuments(a: CaseDocument, b: CaseDocument): number {
  return (
    a.day_offset - b.day_offset ||
    (a.time_label || '').localeCompare(b.time_label || '', 'cs') ||
    a.doc_id.localeCompare(b.doc_id, 'cs')
  );
}

export function parseDateOnly(value: string): Date | null {
  const match = DATE_PREFIX.exec(value);
  if (!match) return null;
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (!Number.isInteger(year) || !Number.isInteger(month) || !Number.isInteger(day)) {
    return null;
  }
  const date = new Date(Date.UTC(year, month - 1, day));
  return Number.isNaN(date.getTime()) ? null : date;
}

/**
 * Use the operation-day document as the calendar anchor. Falling back to the document
 * closest to D+0 keeps old records usable when the operation protocol is missing.
 */
export function findDateAnchor(documents: readonly CaseDocument[]): DateAnchor | null {
  const dated = documents
    .map((document) => ({ document, date: parseDateOnly(document.date_raw) }))
    .filter((item): item is { document: CaseDocument; date: Date } => item.date !== null);
  if (dated.length === 0) return null;
  const operationDay = dated.find((item) => item.document.day_offset === 0);
  const chosen =
    operationDay ??
    dated.reduce((best, item) =>
      Math.abs(item.document.day_offset) < Math.abs(best.document.day_offset) ? item : best,
    );
  return { day: chosen.document.day_offset, date: chosen.date };
}

export function dateForDay(day: number, anchor: DateAnchor | null): Date | null {
  if (!anchor) return null;
  return new Date(anchor.date.getTime() + (day - anchor.day) * DAY_MS);
}

export function formatCzechDate(date: Date | null): string {
  return date ? czechDate.format(date) : '';
}

export function formatDay(day: number): string {
  return `D${day >= 0 ? '+' : ''}${day}`;
}

export function formatDateForDay(day: number, anchor: DateAnchor | null): string {
  return formatCzechDate(dateForDay(day, anchor)) || formatDay(day);
}

const DAY_OFFSET = /\bD([+-])(\d+)\b/g;

export function formatDayOffsetsWithDates(
  text: string,
  anchor: DateAnchor | null,
): string {
  if (!anchor) return text;
  return text.replace(DAY_OFFSET, (token, sign: string, value: string) => {
    const day = (sign === '-' ? -1 : 1) * Number(value);
    return formatCzechDate(dateForDay(day, anchor)) || token;
  });
}

export function formatStayRange(
  admitDay: number,
  dischargeDay: number,
  anchor: DateAnchor | null,
): string {
  const admitDate = formatCzechDate(dateForDay(admitDay, anchor));
  const dischargeDate = formatCzechDate(dateForDay(dischargeDay, anchor));
  const start = admitDate || formatDay(admitDay);
  const end = dischargeDate || formatDay(dischargeDay);
  return `${start} až ${end}`;
}
