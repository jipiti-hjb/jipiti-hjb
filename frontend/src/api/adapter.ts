import {
  computeOverallGradeAndCci,
  formatDayLabel,
  gradeRank,
} from '../domain/scoring';
import type {
  BackendCaseContextDto,
  BackendComplicationEventDto,
  BackendQualityAssessmentDto,
  CandidateOption,
  Case,
  CaseLevelCheck,
  ClavienDindoGrade,
  ClinicalDocument,
  ClinicianSignOffRequest,
  DocumentFinding,
  EvidenceSpan,
  TrafficLight,
} from '../types/domain';

const DOC_TYPE_TITLES: Record<string, string> = {
  'INP.ZaverecnaZprava': 'Závěrečná zpráva',
  'INP.Epikriza': 'Epikríza',
  'INP.PrijmaciZprava': 'Příjmací zpráva',
  'INP.HospZprava': 'Hospitalizační zpráva',
  'OPE.Protokol': 'Operační protokol',
  'RIS.Nalez': 'Radiologický nález',
  'LAB.Metoda': 'Mikrobiologie / Lab',
  'AMB.Zaznam': 'Ambulantní záznam',
  'PAC.Anamneza': 'Anamnéza',
  'PAC.Alergie': 'Alergie',
};

const DOC_TYPE_WARDS: Record<string, string> = {
  'OPE.Protokol': 'Operační sál',
  'RIS.Nalez': 'Radiologie',
  'LAB.Metoda': 'Mikrobiologie',
  'AMB.Zaznam': 'Ambulance',
  'INP.ZaverecnaZprava': 'Chirurgická klinika',
  'INP.PrijmaciZprava': 'Chirurgická klinika',
  'PAC.Anamneza': 'Chirurgická klinika',
  'PAC.Alergie': 'Chirurgická klinika',
};

const GRADE_OPTION_LABELS: Record<ClavienDindoGrade, string> = {
  '0': 'Bez pooperační komplikace (stupeň 0)',
  I: 'Odchylka bez farmakologické či invazivní eskalace (stupeň I)',
  II: 'Farmakologická terapie / krevní transfuze / PN (stupeň II)',
  IIIa: 'Intervence bez celkové anestezie (LA) (stupeň IIIa)',
  IIIb: 'Intervence v celkové anestezii (CA) (stupeň IIIb)',
  IVa: 'Selhání jednoho orgánového systému (stupeň IVa)',
  IVb: 'Multiorgánové selhání (stupeň IVb)',
  V: 'Úmrtí pacienta (stupeň V)',
};

export function normalizeTrafficLight(raw: 'Green' | 'Yellow' | 'Red'): TrafficLight {
  if (raw === 'Green') return 'green';
  if (raw === 'Yellow') return 'yellow';
  return 'red';
}

export function inferDocTitle(docType: string): string {
  return DOC_TYPE_TITLES[docType] || docType || 'Lékařská zpráva';
}

export function inferWard(docType: string, content: string): string {
  const pobytMatch = content.match(/Pobyt:\s*([^.\n;]+)/i);
  if (pobytMatch && pobytMatch[1]) {
    const raw = pobytMatch[1].trim();
    if (/jip/i.test(raw)) return 'Chirurgická JIP';
    if (/orim|aro/i.test(raw)) return 'ORIM / ARO';
    if (/standard/i.test(raw)) return 'Standardní oddělení';
    return raw;
  }
  return DOC_TYPE_WARDS[docType] || 'Chirurgická klinika';
}

function buildOptionsForEvent(event: BackendComplicationEventDto): CandidateOption[] {
  const candidates =
    event.candidate_set.length > 0
      ? event.candidate_set
      : event.grade
        ? [event.grade]
        : (['0', 'I', 'II', 'IIIa', 'IIIb'] as ClavienDindoGrade[]);

  return candidates.map((g) => ({
    label: GRADE_OPTION_LABELS[g] || `Stupeň ${g}`,
    grade: g,
    summary: `${event.deviation.description.slice(0, 80)} (${g})`,
    sameEvent: true,
  }));
}

function determineEventTrafficLight(
  assessmentLight: TrafficLight,
  event: BackendComplicationEventDto,
  hasUngrounded: boolean,
): TrafficLight {
  if (hasUngrounded) return 'red';
  if (event.candidate_set.length > 1) return 'yellow';
  if (assessmentLight === 'red') return 'red';
  if (assessmentLight === 'yellow') return 'yellow';
  return 'green';
}

function tagForTrafficLight(light: TrafficLight): string {
  if (light === 'green') return 'Návrh modelu';
  if (light === 'yellow') return 'Nejistota';
  return 'Rozpor / ruční určení';
}

function isSpanGroundedInContent(span: EvidenceSpan, content: string): boolean {
  if (
    span.charStart !== null &&
    span.charEnd !== null &&
    span.charStart >= 0 &&
    span.charEnd > span.charStart &&
    span.charEnd <= content.length
  ) {
    return true;
  }
  return Boolean(span.text && content.includes(span.text));
}

/**
 * Normalize backend QualityAssessment + optional FHIR CaseContext into the
 * clinical review Case model. Handles missing /context gracefully by
 * synthesizing ClinicalDocument entries from EvidenceSpans.
 */
export function adaptBackendCase(
  assessmentDto: BackendQualityAssessmentDto,
  contextDto: BackendCaseContextDto | null,
): Case {
  const assessmentLight = normalizeTrafficLight(assessmentDto.traffic_light);
  const alreadyFinalized = assessmentDto.status !== 'preliminary';

  // 1. Build ClinicalDocuments map from context or synthesize from evidence
  const docsMap = new Map<string, ClinicalDocument>();

  if (contextDto && contextDto.documents.length > 0) {
    for (const d of contextDto.documents) {
      docsMap.set(d.doc_id, {
        docId: d.doc_id,
        dateRaw: d.date_raw,
        dayOffset: d.day_offset,
        dayLabel: formatDayLabel(d.day_offset),
        timeLabel: d.time_label,
        docType: d.doc_type,
        docTitle: inferDocTitle(d.doc_type),
        ward: inferWard(d.doc_type, d.content),
        content: d.content,
        findings: [],
      });
    }
  } else {
    // Graceful client-side adaptation when /context endpoint is unavailable
    for (const ev of assessmentDto.events) {
      for (const sp of ev.evidence) {
        if (!sp.doc_id || sp.doc_id === 'unknown') continue;
        const existing = docsMap.get(sp.doc_id);
        if (!existing) {
          docsMap.set(sp.doc_id, {
            docId: sp.doc_id,
            dateRaw: formatDayLabel(ev.day_offset),
            dayOffset: ev.day_offset,
            dayLabel: formatDayLabel(ev.day_offset),
            timeLabel: '',
            docType: 'ClinicalDocument',
            docTitle: `Dokument ${sp.doc_id}`,
            ward: 'Chirurgická klinika',
            content: sp.text,
            findings: [],
          });
        } else if (!existing.content.includes(sp.text)) {
          existing.content = `${existing.content}\n\n${sp.text}`;
        }
      }
    }
  }

  // 2. Map backend ComplicationEvents to document-level findings and case-level checks
  const caseChecks: CaseLevelCheck[] = [];

  assessmentDto.events.forEach((ev, evIdx) => {
    const eventLabel = `Událost ${evIdx + 1} · ${ev.deviation.description.slice(0, 48)}${ev.deviation.description.length > 48 ? '…' : ''}`;
    const spansByDoc = new Map<string, EvidenceSpan[]>();
    const ungroundedSpans: EvidenceSpan[] = [];

    for (const rawSpan of ev.evidence) {
      const span: EvidenceSpan = {
        docId: rawSpan.doc_id,
        text: rawSpan.text,
        charStart: rawSpan.char_start,
        charEnd: rawSpan.char_end,
      };
      const targetDoc = docsMap.get(span.docId);
      if (targetDoc && isSpanGroundedInContent(span, targetDoc.content)) {
        const list = spansByDoc.get(span.docId) ?? [];
        list.push(span);
        spansByDoc.set(span.docId, list);
      } else {
        ungroundedSpans.push(span);
      }
    }

    const eventLight = determineEventTrafficLight(
      assessmentLight,
      ev,
      ungroundedSpans.length > 0 && spansByDoc.size === 0,
    );

    const options = buildOptionsForEvent(ev);
    const titleBase = ev.deviation.description;
    const candidatePrefix =
      ev.candidate_set.length > 1 ? `Candidate Set {${ev.candidate_set.join(', ')}}: ` : '';

    // Attach grounded spans to their ClinicalDocuments
    let docBindingIndex = 0;
    for (const [docId, docSpans] of spansByDoc.entries()) {
      const doc = docsMap.get(docId);
      if (!doc) continue;
      const finding: DocumentFinding = {
        id: `${ev.event_id}__${docId}__${docBindingIndex++}`,
        trafficLight: eventLight,
        tag: tagForTrafficLight(eventLight),
        eventId: ev.event_id,
        eventLabel,
        title:
          eventLight === 'green' && ev.grade
            ? `${titleBase} (Clavien-Dindo ${ev.grade})`
            : `${candidatePrefix}${titleBase}`,
        footnote: ev.rule_reason || undefined,
        evidenceSpans: docSpans,
        proposedGrade: ev.grade ?? undefined,
        proposedSummary: ev.deviation.description,
        candidateSet: ev.candidate_set,
        options: eventLight === 'green' ? undefined : options,
        resolved: alreadyFinalized,
        finalGrade: alreadyFinalized ? ev.grade : undefined,
        finalSummary: alreadyFinalized ? ev.deviation.description : undefined,
      };
      doc.findings.push(finding);
    }

    // Never drop ungrounded spans — surface them in the top Case-level check banner
    if (ungroundedSpans.length > 0) {
      const links = Array.from(spansByDoc.keys())
        .map((id) => {
          const d = docsMap.get(id);
          return d ? { docId: id, label: `${d.docTitle}, ${d.dayLabel}` } : null;
        })
        .filter((x): x is { docId: string; label: string } => x !== null);

      caseChecks.push({
        id: `ungrounded_${ev.event_id}`,
        trafficLight: 'red',
        tag: 'Neukotvený důkaz',
        eventId: ev.event_id,
        eventLabel,
        title: `${ev.deviation.description} — citace bez přesného offsetu: „${ungroundedSpans[0]?.text ?? ''}“`,
        links,
        options,
        resolved: alreadyFinalized,
        finalGrade: alreadyFinalized ? ev.grade : undefined,
        finalSummary: alreadyFinalized ? ev.deviation.description : undefined,
      });
    }
  });

  // If the backend assessment has zero complication events AND is non-green (e.g. uncalibrated Red grade 0),
  // expose a single case-level verification check so the clinician explicitly confirms grade 0 before sign-off.
  if (assessmentDto.events.length === 0 && !alreadyFinalized) {
    const candidateGrades: ClavienDindoGrade[] =
      assessmentDto.candidate_set.length > 0 ? [...assessmentDto.candidate_set] : [assessmentDto.grade];
    const checkOptions: CandidateOption[] = candidateGrades.map((g) => ({
      label: GRADE_OPTION_LABELS[g] || `Stupeň ${g}`,
      grade: g,
      summary: g === '0' ? 'Bez pooperační komplikace' : `Klasifikace ${g}`,
    }));
    caseChecks.push({
      id: `case_assessment_${assessmentDto.assessment_id}`,
      trafficLight: assessmentLight,
      tag: tagForTrafficLight(assessmentLight),
      eventId: 'case_overall',
      eventLabel: 'Celopřípadové posouzení',
      title: assessmentDto.explanation_cs,
      links: [],
      options: checkOptions,
      resolved: false,
    });
  }

  // Reverse chronological sort (newest day/time first)
  const documents = [...docsMap.values()].sort(
    (a, b) =>
      b.dayOffset - a.dayOffset ||
      b.timeLabel.localeCompare(a.timeLabel) ||
      b.docId.localeCompare(a.docId),
  );

  const admitDay =
    contextDto?.admit_day ??
    (documents.length > 0 ? Math.min(...documents.map((d) => d.dayOffset)) : 0);
  const dischargeDay =
    contextDto?.discharge_day ??
    (documents.length > 0 ? Math.max(...documents.map((d) => d.dayOffset)) : 0);

  const primaryProcedure =
    contextDto?.operation_titles?.[0]
      ? `${contextDto.operation_titles[0]}, D+0`
      : 'Chirurgický výkon, D+0';

  return {
    caseId: assessmentDto.case_id,
    sex: contextDto?.sex ?? null,
    age: contextDto?.age ?? null,
    diagnosisCode: contextDto?.diagnosis_code ?? null,
    primaryProcedure,
    admitDay,
    dischargeDay,
    documents,
    caseChecks,
    assessment: {
      assessmentId: assessmentDto.assessment_id,
      caseId: assessmentDto.case_id,
      version: assessmentDto.version,
      status: assessmentDto.status,
      trafficLight: assessmentLight,
      explanationCs: assessmentDto.explanation_cs,
      grade: assessmentDto.grade,
      candidateSet: assessmentDto.candidate_set,
      cci: assessmentDto.cci,
      signedBy: assessmentDto.signed_by,
      originalAiDraftId: assessmentDto.original_ai_draft_id,
      replacesAssessmentId: assessmentDto.replaces_assessment_id,
    },
    source: 'backend',
    backendEventIds: assessmentDto.events.map((e) => e.event_id),
  };
}

/**
 * Build a valid backend ClinicianSignOffRequest respecting all jipiti.service.revise_assessment invariants.
 */
export function buildSignOffRequest(
  currentCase: Case,
  documents: readonly ClinicalDocument[],
  caseChecks: readonly CaseLevelCheck[],
  suffixD: boolean,
  practitioner = 'Practitioner/surgeon',
): ClinicianSignOffRequest {
  const { grade, events } = computeOverallGradeAndCci(documents, caseChecks);
  const { assessment, backendEventIds } = currentCase;

  // Map resolved grades back to known backend event_ids
  const eventGrades: Record<string, ClavienDindoGrade> = {};
  const knownBackendSet = new Set(backendEventIds);

  for (const doc of documents) {
    for (const f of doc.findings) {
      if (f.resolved && f.finalGrade && knownBackendSet.has(f.eventId)) {
        const existing = eventGrades[f.eventId];
        if (!existing || gradeRank(f.finalGrade) > gradeRank(existing)) {
          eventGrades[f.eventId] = f.finalGrade;
        }
      }
    }
  }
  for (const check of caseChecks) {
    if (check.resolved && check.finalGrade && knownBackendSet.has(check.eventId)) {
      const existing = eventGrades[check.eventId];
      if (!existing || gradeRank(check.finalGrade) > gradeRank(existing)) {
        eventGrades[check.eventId] = check.finalGrade;
      }
    }
  }

  // Pick valid action according to backend revise_assessment rules
  let action: ClinicianSignOffRequest['action'];
  if (assessment.status !== 'preliminary') {
    action = 'amend';
  } else if (
    assessment.trafficLight === 'green' &&
    grade === assessment.grade &&
    Object.values(eventGrades).every((g) => g === assessment.grade)
  ) {
    action = 'confirm';
  } else if (
    assessment.trafficLight === 'yellow' &&
    assessment.candidateSet.length > 1 &&
    assessment.candidateSet.includes(grade)
  ) {
    action = 'select';
  } else {
    action = 'correct';
  }

  const eventSummaryParts = events.map((ev) => `${ev.label} (${ev.grade})`);
  const baseComment =
    eventSummaryParts.length > 0
      ? `Klinická revize dokončena: ${eventSummaryParts.join('; ')}.`
      : 'Klinická revize dokončena: bez pooperační komplikace.';
  const commentCs = suffixD
    ? `${baseComment} Přetrvávající postižení při propuštění (sufix d).`
    : baseComment;

  return {
    action,
    practitioner,
    grade: action === 'confirm' ? null : grade,
    comment_cs: commentCs,
    event_grades: eventGrades,
  };
}
