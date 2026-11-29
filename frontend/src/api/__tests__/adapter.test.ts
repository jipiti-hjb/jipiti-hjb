import { describe, expect, it } from 'vitest';
import { adaptBackendCase, buildSignOffRequest } from '../adapter';
import type { BackendCaseContextDto, BackendQualityAssessmentDto } from '../../types/domain';

const sampleAssessment: BackendQualityAssessmentDto = {
  assessment_id: 'SYN-DEMO-qa-v1-preliminary',
  case_id: 'SYN-DEMO',
  version: 1,
  status: 'preliminary',
  traffic_light: 'Red',
  explanation_cs: 'Kalibrovaný model není nastaven; vyžadována klinická kontrola.',
  grade: 'IIIb',
  candidate_set: ['IIIb'],
  cci: 33.7,
  findings: [
    {
      finding_id: 'F1',
      kind: 'deviation',
      content: 'Provedena relaparotomie v celkové anestézii s drenáží.',
      why: 'Intervence v celkové anestezii (CA).',
      day_offset: 5,
      evidence: [
        {
          doc_id: 'SYN-DEMO-D002-abcd1234',
          text: 'Provedena relaparotomie v celkové anestézii s drenáží.',
          char_start: 47,
          char_end: 101,
        },
        {
          doc_id: 'SYN-DEMO-D999-missing',
          text: 'Neukotvený text z chybějícího dokumentu.',
          char_start: null,
          char_end: null,
        },
      ],
      target_finding_ids: [],
    },
    {
      finding_id: 'F2',
      kind: 'intervention',
      content: 'Provedena relaparotomie v celkové anestezii s drenáží.',
      why: 'Terapeutická eskalace v celkové anestezii.',
      day_offset: 5,
      evidence: [
        {
          doc_id: 'SYN-DEMO-D002-abcd1234',
          text: 'Provedena relaparotomie v celkové anestezii s drenáží.',
          char_start: 47,
          char_end: 101,
        },
      ],
      target_finding_ids: ['F1'],
    },
  ],
  why: 'Relaparotomie v celkové anestezii odpovídá stupni IIIb.',
  missing_information: [],
  ungrounded_evidence: true,
  signed_by: null,
  original_ai_draft_id: null,
  replaces_assessment_id: null,
};

const sampleContext: BackendCaseContextDto = {
  case_id: 'SYN-DEMO',
  sex: 'muž',
  age: 64,
  diagnosis_code: 'D136',
  admit_day: -1,
  discharge_day: 7,
  operation_titles: ['Pankreatoduodenektomie'],
  documents: [
    {
      doc_id: 'SYN-DEMO-D003-efgh5678',
      doc_type: 'INP.ZaverecnaZprava',
      day_offset: 7,
      time_label: '10:00',
      date_raw: '2024-01-08T10:00:00Z',
      description: 'INP.ZaverecnaZprava D+7',
      content: 'PRŮBĚH HOSPITALIZACE: D+5 relaparotomie v celkové anestézii.',
    },
    {
      doc_id: 'SYN-DEMO-D002-abcd1234',
      doc_type: 'INP.Epikriza',
      day_offset: 5,
      time_label: '14:00',
      date_raw: '2024-01-06T14:00:00Z',
      description: 'INP.Epikriza D+5',
      content:
        'Pro kolekci v prostoru anastomózy indikována revize. Provedena relaparotomie v celkové anestézii s drenáží.',
    },
    {
      doc_id: 'SYN-DEMO-D000-00001111',
      doc_type: 'OPE.Protokol',
      day_offset: 0,
      time_label: '08:00',
      date_raw: '2024-01-01T08:00:00Z',
      description: 'OPE.Protokol D+0',
      content: 'Pacient [muž, 64 let]. Název operace: Pankreatoduodenektomie.',
    },
  ],
};

describe('Backend response adapter', () => {
  it('normalizes backend QualityAssessment + FHIR CaseContext into domain Case with ungrounded span check', () => {
    const adapted = adaptBackendCase(sampleAssessment, sampleContext);

    expect(adapted.caseId).toBe('SYN-DEMO');
    expect(adapted.sex).toBe('muž');
    expect(adapted.age).toBe(64);
    expect(adapted.primaryProcedure).toBe('Pankreatoduodenektomie, D+0');
    expect(adapted.documents).toHaveLength(3);

    // Reverse chronological order: D+7, D+5, D+0
    expect(adapted.documents.map((d) => d.dayOffset)).toEqual([7, 5, 0]);

    // Grounded finding attached to D+5 document
    const docD5 = adapted.documents.find((d) => d.docId === 'SYN-DEMO-D002-abcd1234');
    expect(docD5?.findings).toHaveLength(1);
    expect(docD5?.findings[0]?.eventId).toBe('F1');
    expect(docD5?.findings[0]?.trafficLight).toBe('red');

    // Ungrounded span is elevated to CaseLevelCheck and never dropped
    expect(adapted.caseChecks).toHaveLength(1);
    expect(adapted.caseChecks[0]?.trafficLight).toBe('red');
    expect(adapted.caseChecks[0]?.tag).toBe('Neukotvený důkaz');
  });

  it('gracefully synthesizes ClinicalDocuments when /context endpoint is unavailable', () => {
    const adapted = adaptBackendCase(sampleAssessment, null);
    expect(adapted.documents).toHaveLength(2);
    const d5 = adapted.documents.find((d) => d.docId === 'SYN-DEMO-D002-abcd1234');
    expect(d5?.content).toContain('relaparotomie');
  });

  it('builds valid backend ClinicianSignOffRequest for Red -> correct and final -> amend', () => {
    const adapted = adaptBackendCase(sampleAssessment, sampleContext);
    const resolvedDocs = adapted.documents.map((doc) => ({
      ...doc,
      findings: doc.findings.map((f) => ({
        ...f,
        resolved: true,
        finalGrade: 'IIIb' as const,
        finalSummary: 'Relaparotomie v CA',
      })),
    }));
    const resolvedChecks = adapted.caseChecks.map((c) => ({
      ...c,
      resolved: true,
      finalGrade: 'IIIb' as const,
      finalSummary: 'Relaparotomie v CA',
    }));

    const payload = buildSignOffRequest(adapted, resolvedDocs, resolvedChecks, true);
    expect(payload.action).toBe('correct');
    expect(payload.grade).toBe('IIIb');
    expect(payload.comment_cs).toContain('sufix d');
    expect('event_grades' in payload).toBe(false);

    const amendPayload = buildSignOffRequest(
      { ...adapted, assessment: { ...adapted.assessment, status: 'final' } },
      resolvedDocs,
      resolvedChecks,
      false,
    );
    expect(amendPayload.action).toBe('amend');
    expect(amendPayload.grade).toBe('IIIb');
  });
});
