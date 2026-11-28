export const GRADE_ORDER = ['0', 'I', 'II', 'IIIa', 'IIIb', 'IVa', 'IVb', 'V'] as const;

export type ClavienDindoGrade = (typeof GRADE_ORDER)[number];

export type TrafficLight = 'green' | 'yellow' | 'red';

export type AssessmentStatus = 'preliminary' | 'final' | 'amended';

export type CandidateSet = readonly ClavienDindoGrade[];

export interface EvidenceSpan {
  docId: string;
  text: string;
  charStart: number | null;
  charEnd: number | null;
}

export interface CandidateOption {
  label: string;
  grade: ClavienDindoGrade | null;
  summary: string;
  sameEvent?: boolean;
  separateEvent?: boolean;
}

export interface DocumentFinding {
  id: string;
  trafficLight: TrafficLight;
  tag: string;
  eventId: string;
  eventLabel?: string;
  title: string;
  footnote?: string;
  relatedDocId?: string;
  relatedDocLabel?: string;
  evidenceSpans: EvidenceSpan[];
  proposedGrade?: ClavienDindoGrade;
  proposedSummary?: string;
  candidateSet?: CandidateSet;
  options?: CandidateOption[];
  resolved: boolean;
  finalGrade?: ClavienDindoGrade | null;
  finalSummary?: string;
  forceSeparate?: boolean;
}

export interface CaseLevelCheck {
  id: string;
  trafficLight: TrafficLight;
  tag: string;
  eventId: string;
  eventLabel?: string;
  title: string;
  links: Array<{ docId: string; label: string }>;
  options: CandidateOption[];
  resolved: boolean;
  finalGrade?: ClavienDindoGrade | null;
  finalSummary?: string;
  separateEvent?: boolean;
}

export interface ClinicalDocument {
  docId: string;
  dateRaw: string;
  dayOffset: number;
  dayLabel: string;
  timeLabel: string;
  docType: string;
  docTitle: string;
  ward: string;
  content: string;
  findings: DocumentFinding[];
}

export interface ComplicationEvent {
  eventId: string;
  label: string;
  grade: ClavienDindoGrade;
  days: string[];
  summary: string;
}

export interface QualityAssessment {
  assessmentId: string;
  caseId: string;
  version: number;
  status: AssessmentStatus;
  trafficLight: TrafficLight;
  explanationCs: string;
  grade: ClavienDindoGrade;
  candidateSet: CandidateSet;
  cci: number;
  signedBy: string | null;
  originalAiDraftId: string | null;
  replacesAssessmentId: string | null;
}

export interface Case {
  caseId: string;
  sex: string | null;
  age: number | null;
  diagnosisCode: string | null;
  primaryProcedure: string;
  admitDay: number;
  dischargeDay: number;
  documents: ClinicalDocument[];
  caseChecks: CaseLevelCheck[];
  assessment: QualityAssessment;
  source: 'backend' | 'mock';
  backendEventIds: string[];
}

export interface ClinicianSignOffRequest {
  action: 'confirm' | 'select' | 'correct' | 'amend';
  practitioner: string;
  grade: ClavienDindoGrade | null;
  comment_cs: string;
  event_grades: Record<string, ClavienDindoGrade>;
}

/** Raw backend Pydantic contracts from jipiti.models & jipiti.store */
export interface BackendEvidenceSpanDto {
  doc_id: string;
  text: string;
  char_start: number | null;
  char_end: number | null;
}

export interface BackendInterventionDto {
  description: string;
  category: 'none' | 'medication' | 'procedure' | 'organ_support' | 'death';
  anesthesia: 'NONE' | 'UNKNOWN' | 'LA' | 'CA' | 'INTRINSIC';
  organ_systems: number;
}

export interface BackendComplicationEventDto {
  event_id: string;
  day_offset: number;
  deviation: { description: string };
  interventions: BackendInterventionDto[];
  evidence: BackendEvidenceSpanDto[];
  perspective: 'full' | 'masked' | 'both';
  causal_group: string | null;
  grade: ClavienDindoGrade | null;
  candidate_set: ClavienDindoGrade[];
  rule_reason: string;
}

export interface BackendQualityAssessmentDto {
  assessment_id: string;
  case_id: string;
  version: number;
  status: AssessmentStatus;
  traffic_light: 'Green' | 'Yellow' | 'Red';
  explanation_cs: string;
  grade: ClavienDindoGrade;
  candidate_set: ClavienDindoGrade[];
  cci: number;
  events: BackendComplicationEventDto[];
  signed_by: string | null;
  original_ai_draft_id: string | null;
  replaces_assessment_id: string | null;
}

export interface BackendCaseContextDocumentDto {
  doc_id: string;
  doc_type: string;
  day_offset: number;
  time_label: string;
  date_raw: string;
  description: string;
  content: string;
}

export interface BackendCaseContextDto {
  case_id: string;
  sex: string | null;
  age: number | null;
  diagnosis_code: string | null;
  admit_day: number;
  discharge_day: number;
  operation_titles: string[];
  documents: BackendCaseContextDocumentDto[];
}
