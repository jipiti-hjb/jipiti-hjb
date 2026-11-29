import { computeOverallGradeAndCci, formatDayLabel } from '../domain/scoring';
import type {
  BackendCaseContextDto,
  BackendEvidenceSpanDto,
  BackendFindingDto,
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
  'INP.PrijmaciZprava': 'Přijímací zpráva',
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

function buildOptions(
  candidateSet: readonly ClavienDindoGrade[],
  fallbackGrade: ClavienDindoGrade,
): CandidateOption[] {
  const candidates = candidateSet.length > 0 ? candidateSet : [fallbackGrade];
  return candidates.map((grade) => ({
    label: GRADE_OPTION_LABELS[grade] || `Stupeň ${grade}`,
    grade,
    summary: grade === '0' ? 'Bez pooperační komplikace' : `Klasifikace ${grade}`,
    sameEvent: true,
  }));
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

function findingTrafficLight(
  assessmentLight: TrafficLight,
  candidateSet: readonly ClavienDindoGrade[],
  hasUngrounded: boolean,
): TrafficLight {
  if (hasUngrounded) return 'red';
  if (candidateSet.length > 1) return 'yellow';
  return assessmentLight;
}

interface FindingGroup {
  root: BackendFindingDto;
  members: BackendFindingDto[];
}

/**
 * Group typed findings into one review item per deviation. Interventions that target the
 * deviation are folded into the same item so the UI's CCI arithmetic does not double-count it.
 */
function groupFindings(findings: readonly BackendFindingDto[]): FindingGroup[] {
  const eventFindings = findings.filter((finding) => finding.kind !== 'context');
  const deviations = eventFindings.filter((finding) => finding.kind === 'deviation');
  if (deviations.length > 0) {
    return deviations.map((root) => ({
      root,
      members: eventFindings.filter(
        (finding) =>
          finding.finding_id === root.finding_id ||
          finding.target_finding_ids.includes(root.finding_id),
      ),
    }));
  }
  return eventFindings.map((root) => ({ root, members: [root] }));
}

function groupEvidence(group: FindingGroup): BackendEvidenceSpanDto[] {
  const seen = new Set<string>();
  const spans: BackendEvidenceSpanDto[] = [];
  for (const finding of group.members) {
    for (const span of finding.evidence) {
      const key = `${span.doc_id}|${span.char_start ?? ''}|${span.char_end ?? ''}|${span.text}`;
      if (seen.has(key)) continue;
      seen.add(key);
      spans.push(span);
    }
  }
  return spans;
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
  const candidateSet =
    assessmentDto.candidate_set.length > 0
      ? assessmentDto.candidate_set
      : assessmentDto.grade
        ? [assessmentDto.grade]
        : (['0'] as ClavienDindoGrade[]);
  const overallGrade = assessmentDto.grade ?? candidateSet[0] ?? '0';
  const groups = groupFindings(assessmentDto.findings);

  const docsMap = new Map<string, ClinicalDocument>();

  if (contextDto && contextDto.documents.length > 0) {
    for (const doc of contextDto.documents) {
      docsMap.set(doc.doc_id, {
        docId: doc.doc_id,
        dateRaw: doc.date_raw,
        dayOffset: doc.day_offset,
        dayLabel: formatDayLabel(doc.day_offset),
        timeLabel: doc.time_label,
        docType: doc.doc_type,
        docTitle: inferDocTitle(doc.doc_type),
        ward: inferWard(doc.doc_type, doc.content),
        content: doc.content,
        findings: [],
      });
    }
  } else {
    for (const group of groups) {
      const dayOffset = group.root.day_offset ?? 0;
      for (const span of groupEvidence(group)) {
        if (!span.doc_id) continue;
        const existing = docsMap.get(span.doc_id);
        if (!existing) {
          docsMap.set(span.doc_id, {
            docId: span.doc_id,
            dateRaw: formatDayLabel(dayOffset),
            dayOffset,
            dayLabel: formatDayLabel(dayOffset),
            timeLabel: '',
            docType: 'ClinicalDocument',
            docTitle: `Dokument ${span.doc_id}`,
            ward: 'Chirurgická klinika',
            content: span.text,
            findings: [],
          });
        } else if (!existing.content.includes(span.text)) {
          existing.content = `${existing.content}\n\n${span.text}`;
        }
      }
    }
  }

  const caseChecks: CaseLevelCheck[] = [];

  groups.forEach((group, groupIndex) => {
    const eventLabel = `Událost ${groupIndex + 1} · ${group.root.content.slice(0, 48)}${
      group.root.content.length > 48 ? '…' : ''
    }`;
    const spansByDoc = new Map<string, EvidenceSpan[]>();
    const ungroundedSpans: EvidenceSpan[] = [];

    for (const rawSpan of groupEvidence(group)) {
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

    const eventLight = findingTrafficLight(
      assessmentLight,
      candidateSet,
      ungroundedSpans.length > 0 && spansByDoc.size === 0,
    );
    const options = buildOptions(candidateSet, overallGrade);
    const candidatePrefix =
      candidateSet.length > 1 ? `Candidate Set {${candidateSet.join(', ')}}: ` : '';

    let docBindingIndex = 0;
    for (const [docId, docSpans] of spansByDoc.entries()) {
      const doc = docsMap.get(docId);
      if (!doc) continue;
      const finding: DocumentFinding = {
        id: `${group.root.finding_id}__${docId}__${docBindingIndex++}`,
        trafficLight: eventLight,
        tag: tagForTrafficLight(eventLight),
        eventId: group.root.finding_id,
        eventLabel,
        title:
          eventLight === 'green'
            ? `${group.root.content} (Clavien-Dindo ${overallGrade})`
            : `${candidatePrefix}${group.root.content}`,
        footnote: group.root.why || undefined,
        evidenceSpans: docSpans,
        proposedGrade: overallGrade,
        proposedSummary: group.root.content,
        candidateSet,
        options: eventLight === 'green' ? undefined : options,
        resolved: alreadyFinalized,
        finalGrade: alreadyFinalized ? overallGrade : undefined,
        finalSummary: alreadyFinalized ? group.root.content : undefined,
      };
      doc.findings.push(finding);
    }

    if (ungroundedSpans.length > 0) {
      const links = Array.from(spansByDoc.keys())
        .map((id) => {
          const doc = docsMap.get(id);
          return doc ? { docId: id, label: `${doc.docTitle}, ${doc.dayLabel}` } : null;
        })
        .filter((item): item is { docId: string; label: string } => item !== null);

      caseChecks.push({
        id: `ungrounded_${group.root.finding_id}`,
        trafficLight: 'red',
        tag: 'Neukotvený důkaz',
        eventId: group.root.finding_id,
        eventLabel,
        title: `${group.root.content} — citace bez přesného offsetu: „${
          ungroundedSpans[0]?.text ?? ''
        }“`,
        links,
        options,
        resolved: alreadyFinalized,
        finalGrade: alreadyFinalized ? overallGrade : undefined,
        finalSummary: alreadyFinalized ? group.root.content : undefined,
      });
    }
  });

  // A grade-0 or unresolved case still needs an explicit case-level verification check.
  if (groups.length === 0 && !alreadyFinalized) {
    caseChecks.push({
      id: `case_assessment_${assessmentDto.assessment_id}`,
      trafficLight: assessmentLight,
      tag: tagForTrafficLight(assessmentLight),
      eventId: 'case_overall',
      eventLabel: 'Celopřípadové posouzení',
      title: assessmentDto.explanation_cs,
      links: [],
      options: buildOptions(candidateSet, overallGrade),
      resolved: false,
    });
  }

  const documents = [...docsMap.values()].sort(
    (a, b) =>
      b.dayOffset - a.dayOffset ||
      b.timeLabel.localeCompare(a.timeLabel) ||
      b.docId.localeCompare(a.docId),
  );

  const admitDay =
    contextDto?.admit_day ??
    (documents.length > 0 ? Math.min(...documents.map((doc) => doc.dayOffset)) : 0);
  const dischargeDay =
    contextDto?.discharge_day ??
    (documents.length > 0 ? Math.max(...documents.map((doc) => doc.dayOffset)) : 0);

  const primaryProcedure = contextDto?.operation_titles?.[0]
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
      grade: overallGrade,
      candidateSet,
      cci: assessmentDto.cci ?? 0,
      signedBy: assessmentDto.signed_by,
      originalAiDraftId: assessmentDto.original_ai_draft_id,
      replacesAssessmentId: assessmentDto.replaces_assessment_id,
    },
    source: 'backend',
    backendEventIds: groups.map((group) => group.root.finding_id),
  };
}

/**
 * Build a valid backend ClinicianSignOffRequest respecting the current
 * select/correct/amend contract. The backend owns the final grade and CCI.
 */
export function buildSignOffRequest(
  currentCase: Case,
  documents: readonly ClinicalDocument[],
  caseChecks: readonly CaseLevelCheck[],
  suffixD: boolean,
  practitioner = 'Practitioner/surgeon',
): ClinicianSignOffRequest {
  const { grade, events } = computeOverallGradeAndCci(documents, caseChecks);
  const { assessment } = currentCase;

  let action: ClinicianSignOffRequest['action'];
  if (assessment.status !== 'preliminary') {
    action = 'amend';
  } else if (assessment.candidateSet.length > 1 && assessment.candidateSet.includes(grade)) {
    action = 'select';
  } else {
    action = 'correct';
  }

  const eventSummaryParts = events.map((event) => `${event.label} (${event.grade})`);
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
    grade,
    comment_cs: commentCs,
  };
}
