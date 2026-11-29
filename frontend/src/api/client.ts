import type {
  CaseContext,
  CaseListResponse,
  QualityAssessment,
  SignOffRequest,
} from './types';

export class ApiError extends Error {
  readonly status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

function baseUrl(): string {
  return ((import.meta.env.VITE_API_BASE_URL as string | undefined) ?? '').replace(/\/+$/, '');
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === 'string' && body.detail.trim()) return body.detail;
  } catch {
    // Non-JSON error body; fall through to the status message.
  }
  if (response.status === 404) return 'Záznam nebyl nalezen.';
  if (response.status === 422) return 'Požadavek neobsahuje platná data.';
  if (response.status >= 500) return 'Server nemohl požadavek zpracovat. Zkuste to znovu.';
  return `Chyba komunikace se serverem (HTTP ${response.status}).`;
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${baseUrl()}${path}`, {
    headers: { Accept: 'application/json' },
    signal,
  });
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status);
  return (await response.json()) as T;
}

export function fetchCaseList(signal?: AbortSignal): Promise<CaseListResponse> {
  return getJson<CaseListResponse>('/api/v1/cases', signal);
}

export async function fetchCase(
  caseId: string,
  signal?: AbortSignal,
): Promise<{ assessment: QualityAssessment; context: CaseContext }> {
  const encoded = encodeURIComponent(caseId);
  const [assessment, context] = await Promise.all([
    getJson<QualityAssessment>(`/api/v1/cases/${encoded}`, signal),
    getJson<CaseContext>(`/api/v1/cases/${encoded}/context`, signal),
  ]);
  return { assessment, context };
}

export async function submitSignOff(
  caseId: string,
  payload: SignOffRequest,
  signal?: AbortSignal,
): Promise<QualityAssessment> {
  const encoded = encodeURIComponent(caseId);
  const response = await fetch(`${baseUrl()}/api/v1/cases/${encoded}/sign-off`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) throw new ApiError(await errorMessage(response), response.status);
  return (await response.json()) as QualityAssessment;
}
