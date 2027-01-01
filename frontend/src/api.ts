import type { Analysis, DependencyScan, Overview, PatchSuggestion } from './types';

const tokenKey = 'devpilot.access-token';
const apiBaseUrl = import.meta.env.VITE_API_BASE_URL ?? '';

export function getToken(): string | null {
  return localStorage.getItem(tokenKey);
}

export function saveToken(token: string | null): void {
  if (token) localStorage.setItem(tokenKey, token);
  else localStorage.removeItem(tokenKey);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const response = await fetch(`${apiBaseUrl}${path}`, {
    ...init,
    headers: {
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...init?.headers,
    },
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => null) as {
      detail?: string | Array<{ msg?: string }>;
    } | null;
    if (response.status === 401 && token) {
      saveToken(null);
      window.dispatchEvent(new Event('devpilot:unauthorized'));
    }
    const message = typeof detail?.detail === 'string'
      ? detail.detail
      : Array.isArray(detail?.detail)
        ? detail.detail.map(item => item.msg ?? 'Invalid request').join('; ')
        : `Request failed (${response.status})`;
    throw new Error(message);
  }
  return response.json() as Promise<T>;
}

export type Credentials = { email: string; password: string };
export type OTPChallenge = {
  challenge_id: string;
  expires_in_seconds: number;
  resend_after_seconds: number;
  delivery_status: 'sent' | 'failed';
};
export type Classification = {
  category: string;
  engine: string;
  confidence: number;
  metadata: Record<string, unknown>;
  needs_clarification: boolean;
};
export type GitHubRepositoryMetadata = {
  name: string | null;
  full_name: string | null;
  description: string | null;
  primary_language: string | null;
  private: boolean | null;
  default_branch: string | null;
  html_url: string | null;
  archived: boolean | null;
  open_issues: number | null;
};
export type ProblemResolution =
  | { platform: string; manual_input_required: true; message: string }
  | {
      platform: string;
      title: string;
      problem_id: string;
      difficulty: number | null;
      tags: string[];
      official: boolean;
      rating_source: string;
    };
export async function registerAccount(input: {
  full_name: string;
  email: string;
  password: string;
  confirm_password: string;
  accept_terms: boolean;
}) {
  return request<OTPChallenge>('/api/auth/register', { method: 'POST', body: JSON.stringify(input) });
}
export async function loginAccount(credentials: Credentials) {
  return request<OTPChallenge>('/api/auth/login', { method: 'POST', body: JSON.stringify(credentials) });
}
export async function verifyOTP(challengeId: string, otp: string) {
  const result = await request<{ access_token: string; user: { email: string } }>('/api/auth/verify-otp', {
    method: 'POST',
    body: JSON.stringify({ challenge_id: challengeId, otp }),
  });
  saveToken(result.access_token);
  return result.user;
}
export async function resendOTP(challengeId: string) {
  return request<OTPChallenge>('/api/auth/resend-otp', {
    method: 'POST',
    body: JSON.stringify({ challenge_id: challengeId }),
  });
}

export const api = {
  classify: (input: string) => request<Classification>('/api/classify', { method: 'POST', body: JSON.stringify({ input }) }),
  resolveProblem: (input: string) => request<ProblemResolution>('/api/problems/resolve', {
    method: 'POST', body: JSON.stringify({ input }),
  }),
  githubRepository: (input: string) => request<GitHubRepositoryMetadata>('/api/github/repository', {
    method: 'POST', body: JSON.stringify({ input }),
  }),
  analyzeGitHubRepository: (input: string) => request<Analysis>('/api/github/repository/analyze', {
    method: 'POST', body: JSON.stringify({ input }),
  }),
  overview: () => request<Overview>('/api/analytics/overview'),
  analyses: () => request<Analysis[]>('/api/analyses?limit=50'),
  analysis: (id: string) => request<Analysis>(`/api/analyses/${id}`),
  submit: (input: { code: string; language: string; file_name: string; fail_on_severity: string; problem_url?: string }) =>
    request<Analysis>('/api/analyses', { method: 'POST', body: JSON.stringify(input) }),
  diff: (diff: string, failOnSeverity: string) => request<Analysis>(
    '/api/diffs', { method: 'POST', body: JSON.stringify({ diff, fail_on_severity: failOnSeverity }) },
  ),
  aiReview: (id: string) => request<{ analysis_id: string; added_findings: number; provider: string | null }>(
    `/api/analyses/${id}/ai-review`, { method: 'POST' },
  ),
  suggestPatch: (analysisId: string, findingId: string) => request<PatchSuggestion>(
    `/api/analyses/${analysisId}/patch-suggestions?finding_id=${encodeURIComponent(findingId)}`,
    { method: 'POST' },
  ),
  decidePatch: (id: string, decision: 'accepted' | 'rejected') => request<PatchSuggestion>(
    `/api/patch-suggestions/${id}`, { method: 'PATCH', body: JSON.stringify({ decision }) },
  ),
  dependencyScans: () => request<DependencyScan[]>('/api/dependency-scans?limit=20'),
  dependencyScan: (id: string) => request<DependencyScan>(`/api/dependency-scans/${id}`),
  scanDependencies: (input: { ecosystem: 'python' | 'npm'; manifest: string; lockfile: string }) =>
    request<DependencyScan>('/api/dependency-scans', { method: 'POST', body: JSON.stringify(input) }),
  health: () => request<{ llm_configured: boolean }>('/health'),
};
