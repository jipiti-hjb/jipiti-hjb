import { describe, expect, it } from 'vitest';
import {
  computeCci,
  computeComplicationEvents,
  computeOverallGradeAndCci,
  formatCci,
  splitDocumentSegments,
} from '../scoring';
import type { CaseLevelCheck, ClinicalDocument, DocumentFinding } from '../../types/domain';

function makeDoc(
  docId: string,
  dayOffset: number,
  content: string,
  findings: DocumentFinding[],
): ClinicalDocument {
  return {
    docId,
    dateRaw: `D+${dayOffset} 08:00:00`,
    dayOffset,
    dayLabel: `Den +${dayOffset}`,
    timeLabel: '08:00',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content,
    findings,
  };
}

describe('Slankamenac CCI calculation', () => {
  it('returns 0.0 for empty or grade 0 lists', () => {
    expect(computeCci([])).toBe(0.0);
    expect(computeCci(['0'])).toBe(0.0);
    expect(formatCci(0)).toBe('0,0');
  });

  it('matches standard Slankamenac single-event CCI values', () => {
    expect(computeCci(['I'])).toBe(8.7);
    expect(computeCci(['II'])).toBe(20.9);
    expect(computeCci(['IIIa'])).toBe(26.2);
    expect(computeCci(['IIIb'])).toBe(33.7);
    expect(computeCci(['IVa'])).toBe(42.4);
    expect(computeCci(['IVb'])).toBe(46.2);
    expect(computeCci(['V'])).toBe(100.0);
  });

  it('combines independent ComplicationEvents cumulatively and caps at 100', () => {
    // II (1750) + IIIa (2750) = 4500 => sqrt(4500)/2 = 33.541... => 33.5
    expect(computeCci(['II', 'IIIa'])).toBe(33.5);
    // Grade V always yields 100.0 regardless of other events
    expect(computeCci(['II', 'V', 'IIIa'])).toBe(100.0);
    // Many severe events cap at 100.0
    expect(computeCci(['IVb', 'IVb', 'IVb', 'IVb', 'IVb'])).toBe(100.0);
  });
});

describe('ComplicationEvent cascade collapsing', () => {
  it('collapses multiple mentions sharing an eventId to peak grade once in CCI', () => {
    const docD7 = makeDoc('doc_7', 7, 'Absces D+7', [
      {
        id: 'f1',
        trafficLight: 'yellow',
        tag: 'Nejistota',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces',
        title: 'Absces',
        evidenceSpans: [{ docId: 'doc_7', text: 'Absces D+7', charStart: 0, charEnd: 10 }],
        resolved: true,
        finalGrade: 'IIIa',
        finalSummary: 'CT drenáž v LA',
      },
    ]);
    const docD10 = makeDoc('doc_10', 10, 'Pozitivní kultivace', [
      {
        id: 'f2',
        trafficLight: 'green',
        tag: 'Návrh modelu',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces',
        title: 'Kultivace',
        evidenceSpans: [{ docId: 'doc_10', text: 'Pozitivní kultivace', charStart: 0, charEnd: 19 }],
        resolved: true,
        finalGrade: 'II',
        finalSummary: 'Kultivace (ATB)',
      },
    ]);
    const docD24 = makeDoc('doc_24', 24, 'Závěrečná zpráva', [
      {
        id: 'f3',
        trafficLight: 'green',
        tag: 'Návrh modelu',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces',
        title: 'Drenáž',
        evidenceSpans: [{ docId: 'doc_24', text: 'Závěrečná zpráva', charStart: 0, charEnd: 16 }],
        resolved: true,
        finalGrade: 'IIIa',
        finalSummary: 'CT drenáž',
      },
    ]);

    const result = computeOverallGradeAndCci([docD24, docD10, docD7]);
    expect(result.events).toHaveLength(1);
    expect(result.events[0]?.grade).toBe('IIIa');
    expect(result.events[0]?.days).toEqual(['Den +24', 'Den +10', 'Den +7']);
    expect(result.grade).toBe('IIIa');
    expect(result.cci).toBe(26.2);
  });

  it('keeps independent ComplicationEvents and forced-separate reinterventions distinct', () => {
    const docD18 = makeDoc('doc_18', 18, 'Nová drenáž', [
      {
        id: 'f_reint',
        trafficLight: 'yellow',
        tag: 'Nejistota',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces',
        title: 'Opakovaná CT drenáž',
        evidenceSpans: [],
        resolved: true,
        finalGrade: 'IIIa',
        finalSummary: 'Opakovaná CT drenáž',
        forceSeparate: true,
      },
    ]);
    const docD7 = makeDoc('doc_7', 7, 'Absces', [
      {
        id: 'f_orig',
        trafficLight: 'green',
        tag: 'Návrh modelu',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces',
        title: 'První CT drenáž',
        evidenceSpans: [],
        resolved: true,
        finalGrade: 'IIIa',
        finalSummary: 'CT drenáž',
      },
    ]);
    const docD2 = makeDoc('doc_2', 2, 'Transfuze', [
      {
        id: 'f_tx',
        trafficLight: 'yellow',
        tag: 'Nejistota',
        eventId: 'evt_transfusion',
        eventLabel: 'Událost 2 · Transfuze',
        title: 'Transfuze',
        evidenceSpans: [],
        resolved: true,
        finalGrade: 'II',
        finalSummary: 'Pooperační transfuze',
      },
    ]);

    const separateCheck: CaseLevelCheck = {
      id: 'chk_1',
      trafficLight: 'yellow',
      tag: 'Mezidokumentová kontrola',
      eventId: 'evt_abscess',
      title: 'Dvě kolekce',
      links: [{ docId: 'doc_7', label: 'Epikríza, Den +7' }],
      options: [],
      resolved: true,
      finalGrade: 'IIIa',
      finalSummary: 'Druhá samostatná kolekce',
      separateEvent: true,
    };

    const events = computeComplicationEvents([docD18, docD7, docD2], [separateCheck]);
    expect(events).toHaveLength(4);
    // 3 * IIIa (2750) + II (1750) = 10000 => sqrt(10000)/2 = 50.0
    const overall = computeOverallGradeAndCci([docD18, docD7, docD2], [separateCheck]);
    expect(overall.grade).toBe('IIIa');
    expect(overall.cci).toBe(50.0);
  });
});

describe('EvidenceSpan highlight splitting', () => {
  it('splits verbatim prose by exact (charStart, charEnd) offsets', () => {
    const content = 'Obj.: afebrilní. Febrilie 38,5 °C, CRP 317.';
    const findings: DocumentFinding[] = [
      {
        id: 'ann_1',
        trafficLight: 'red',
        tag: 'Rozpor',
        eventId: 'evt_1',
        title: 'Rozpor teploty',
        evidenceSpans: [
          { docId: 'd1', text: 'Obj.: afebrilní', charStart: 0, charEnd: 15 },
          { docId: 'd1', text: 'Febrilie 38,5 °C', charStart: 17, charEnd: 33 },
        ],
        resolved: false,
      },
    ];

    const { segments, ungroundedSpans } = splitDocumentSegments(content, findings);
    expect(ungroundedSpans).toHaveLength(0);
    expect(segments.map((s) => s.text).join('')).toBe(content);
    const highlights = segments.filter((s) => s.type === 'highlight');
    expect(highlights).toHaveLength(2);
    expect(highlights[0]?.text).toBe('Obj.: afebrilní');
    expect(highlights[1]?.text).toBe('Febrilie 38,5 °C');
  });

  it('falls back to text matching when offsets are missing and handles overlapping & ungrounded spans safely', () => {
    const content = 'Provedena relaparotomie v celkové anestézii s drenáží.';
    const findings: DocumentFinding[] = [
      {
        id: 'ann_outer',
        trafficLight: 'red',
        tag: 'Rozpor',
        eventId: 'evt_1',
        title: 'Relaparotomie',
        evidenceSpans: [
          // Fallback text match (offsets null)
          { docId: 'd1', text: 'relaparotomie v celkové anestézii', charStart: null, charEnd: null },
        ],
        resolved: false,
      },
      {
        id: 'ann_overlap',
        trafficLight: 'yellow',
        tag: 'Nejistota',
        eventId: 'evt_1',
        title: 'Anestezie + drenáž',
        evidenceSpans: [
          // Partially overlaps previous span and extends to "s drenáží"
          { docId: 'd1', text: 'celkové anestézii s drenáží', charStart: 26, charEnd: 53 },
          // Completely ungrounded span
          { docId: 'd1', text: 'neexistující citace v textu', charStart: null, charEnd: null },
        ],
        resolved: false,
      },
    ];

    const { segments, ungroundedSpans } = splitDocumentSegments(content, findings);
    // Never drops or duplicates a single character of the clinical document
    expect(segments.map((s) => s.text).join('')).toBe(content);
    // Ungrounded span is preserved and reported
    expect(ungroundedSpans).toHaveLength(1);
    expect(ungroundedSpans[0]?.span.text).toBe('neexistující citace v textu');
  });
});
