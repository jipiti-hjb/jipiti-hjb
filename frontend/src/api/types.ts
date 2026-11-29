export const GRADES = ['0', 'I', 'II', 'IIIa', 'IIIb', 'IVa', 'IVb', 'V'] as const;

export type Grade = (typeof GRADES)[number];

export type AssessmentStatus = 'preliminary' | 'final' | 'amended';
export type TrafficLight = 'Green' | 'Yellow' | 'Red';
export type FindingKind = 'deviation' | 'intervention' | 'context';
export type ReviewDecision = 'confirmed' | 'dismissed' | 'needs_information';

export interface EvidenceSpan {
  doc_id: string;
  text: string;
  char_start: number | null;
  char_end: number | null;
}

export interface Finding {
  finding_id: string;
  kind: FindingKind;
  content: string;
  why: string;
  day_offset: number | null;
  evidence: EvidenceSpan[];
  target_finding_ids: string[];
}

export interface DecisionVerdict {
  model_id: string;
  choice: Grade | null;
  candidates: Grade[];
  confidence: number;
  probabilities: Record<string, number>;
}

export interface EventAssessment {
  grade: Grade | null;
  candidate_grades: Grade[];
  why: string;
  missing_information: string[];
  // Present when a typed-decision model also graded this event (ADR-0009).
  decision?: DecisionVerdict | null;
}

export interface ModelProvenance {
  model_id: string;
  decision_model_id: string;
  structured_output: string;
  prompt_fingerprint: string;
  endpoint: string;
  provider: string;
}

export interface ComplicationEvent {
  event_id: string;
  finding_ids: string[];
  assessment: EventAssessment;
}

export interface EventReview {
  event_id: string;
  decision: ReviewDecision;
  grade?: Grade | null;
  comment: string;
  practitioner: string;
  reviewed_at: string;
}

export interface QualityAssessment {
  assessment_id: string;
  case_id: string;
  version: number;
  status: AssessmentStatus;
  traffic_light: TrafficLight;
  explanation_cs: string;
  grade: Grade | null;
  candidate_set: Grade[];
  cci: number | null;
  findings: Finding[];
  events: ComplicationEvent[];
  why: string;
  missing_information: string[];
  event_reviews: EventReview[];
  provenance?: ModelProvenance | null;
  signed_by: string | null;
  original_ai_draft_id: string | null;
  replaces_assessment_id: string | null;
  ungrounded_evidence: boolean;
}

export interface CaseDocument {
  doc_id: string;
  doc_type: string;
  day_offset: number;
  time_label: string;
  date_raw: string;
  description: string;
  content: string;
}

export interface CaseContext {
  case_id: string;
  sex: string | null;
  age: number | null;
  diagnosis_code: string | null;
  admit_day: number;
  discharge_day: number;
  operation_titles: string[];
  documents: CaseDocument[];
}

export interface CaseSummary {
  case_id: string;
  status: AssessmentStatus;
  traffic_light: TrafficLight;
  grade: Grade | null;
  candidate_set: Grade[];
  cci: number | null;
  version: number;
  signed_by: string | null;
  finding_count: number;
  event_count: number;
  open_review_count: number;
  missing_information_count: number;
  ungrounded_evidence: boolean;
}

export interface EventReviewInput {
  event_id: string;
  decision: ReviewDecision;
  grade?: Grade | null;
  comment: string;
}

export type SignOffAction = 'select' | 'correct' | 'amend';

export interface SignOffRequest {
  action: SignOffAction;
  practitioner: string;
  grade: Grade;
  comment_cs: string;
  event_reviews: EventReviewInput[];
}

export interface CaseListResponse {
  items: CaseSummary[];
}
