import { adaptBackendCase } from './adapter';
import { createMockCase } from './mockData';
import type {
  BackendCaseContextDto,
  BackendQualityAssessmentDto,
  Case,
  ClinicianSignOffRequest,
} from '../types/domain';

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

export function getApiBaseUrl(): string {
  const configured = import.meta.env.VITE_API_BASE_URL as string | undefined;
  return configured ? configured.replace(/\/+$/, '') : '';
}

export function isMockModeEnabled(): boolean {
  if (typeof window !== 'undefined') {
    const params = new URLSearchParams(window.location.search);
    if (params.get('mock') === '1' || params.get('mock') === 'true') return true;
    if (params.get('mock') === '0' || params.get('mock') === 'false') return false;
  }
  return import.meta.env.VITE_USE_MOCK === 'true';
}

export function resolveInitialCaseId(): string {
  if (typeof window !== 'undefined') {
    const params = new URLSearchParams(window.location.search);
    const fromQuery = params.get('caseId')?.trim();
    if (fromQuery) return fromQuery;

    const pathMatch = window.location.pathname.match(/\/cases\/([A-Za-z0-9.-]+)/);
    if (pathMatch?.[1]) return pathMatch[1];
  }

  const configured = (import.meta.env.VITE_DEFAULT_CASE_ID as string | undefined)?.trim();
  if (configured) return configured;

  return isMockModeEnabled() ? 'SYN-0004' : 'SYN-DEMO';
}

async function parseErrorDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string };
    if (typeof body.detail === 'string' && body.detail.trim()) {
      return body.detail;
    }
  } catch {
    // Ignore non-JSON error bodies
  }
  if (response.status === 404) {
    return 'Případ nebyl v systému FHIR nalezen.';
  }
  if (response.status >= 500) {
    return 'Server nemohl požadavek zpracovat. Zkuste to prosím znovu.';
  }
  return `Chyba komunikace se serverem (HTTP ${response.status}).`;
}

export async function fetchCase(caseId: string, signal?: AbortSignal): Promise<Case> {
  if (isMockModeEnabled()) {
    return createMockCase(caseId);
  }

  const base = getApiBaseUrl();
  const encodedId = encodeURIComponent(caseId);

  const [assessmentResp, contextResp] = await Promise.all([
    fetch(`${base}/api/v1/cases/${encodedId}`, {
      headers: { Accept: 'application/json' },
      signal,
    }),
    fetch(`${base}/api/v1/cases/${encodedId}/context`, {
      headers: { Accept: 'application/json' },
      signal,
    }).catch(() => null),
  ]);

  if (!assessmentResp.ok) {
    throw new ApiError(await parseErrorDetail(assessmentResp), assessmentResp.status);
  }

  const assessmentDto = (await assessmentResp.json()) as BackendQualityAssessmentDto;
  let contextDto: BackendCaseContextDto | null = null;
  if (contextResp && contextResp.ok) {
    contextDto = (await contextResp.json()) as BackendCaseContextDto;
  }

  return adaptBackendCase(assessmentDto, contextDto);
}

export async function submitClinicianSignOff(
  caseId: string,
  payload: ClinicianSignOffRequest,
  source: 'backend' | 'mock',
): Promise<BackendQualityAssessmentDto | null> {
  if (source === 'mock') {
    return null;
  }

  const base = getApiBaseUrl();
  const encodedId = encodeURIComponent(caseId);
  const response = await fetch(`${base}/api/v1/cases/${encodedId}/sign-off`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Accept: 'application/json',
    },
    body: JSON.stringify(payload),
  });

  if (!response.ok) {
    throw new ApiError(await parseErrorDetail(response), response.status);
  }

  return (await response.json()) as BackendQualityAssessmentDto;
}
