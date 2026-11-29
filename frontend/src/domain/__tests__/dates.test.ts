import { describe, expect, it } from 'vitest';
import type { CaseDocument } from '../../api/types';
import {
  dateForDay,
  findDateAnchor,
  formatCzechDate,
  formatDateForDay,
  formatDayOffsetsWithDates,
  formatStayRange,
} from '../dates';

function document(day: number, date: string, time = '10:00'): CaseDocument {
  return {
    doc_id: `DOC-${day}`,
    doc_type: 'INP.Epikriza',
    day_offset: day,
    time_label: time,
    date_raw: date,
    description: '',
    content: 'text',
  };
}

describe('case dates', () => {
  it('anchors on the operation day and crosses the year boundary', () => {
    const anchor = findDateAnchor([
      document(6, '2024-01-07'),
      document(0, '2024-01-01'),
      document(-4, '2023-12-28'),
    ]);

    expect(anchor?.day).toBe(0);
    expect(formatDateForDay(-4, anchor)).toBe('28. 12. 2023');
    expect(formatDateForDay(0, anchor)).toBe('1. 1. 2024');
    expect(formatDateForDay(6, anchor)).toBe('7. 1. 2024');
    expect(formatDayOffsetsWithDates('D+0, D-4 a D+6', anchor)).toBe(
      '1. 1. 2024, 28. 12. 2023 a 7. 1. 2024',
    );
  });

  it('falls back to the document closest to D+0', () => {
    const anchor = findDateAnchor([
      document(-3, '2023-12-29'),
      document(-1, '2023-12-31'),
      document(4, '2024-01-05'),
    ]);

    expect(anchor?.day).toBe(-1);
    expect(formatCzechDate(dateForDay(0, anchor))).toBe('1. 1. 2024');
  });

  it('returns no date when the source has none', () => {
    const anchor = findDateAnchor([document(0, '')]);
    expect(anchor).toBeNull();
    expect(formatDateForDay(2, anchor)).toBe('D+2');
    expect(formatDayOffsetsWithDates('D+2', anchor)).toBe('D+2');
  });

  it('formats the stay range with dates', () => {
    const anchor = findDateAnchor([document(0, '2024-01-01')]);
    expect(formatStayRange(-4, 22, anchor)).toBe('28. 12. 2023 až 23. 1. 2024');
  });
});
