/**
 * API client.
 *
 * Every request uses a **relative** `/api` path. That is a deployment
 * requirement, not a style choice: the production web container proxies `/api`
 * to the backend over the private Compose network, so no hostname or port may
 * be compiled into the bundle. It is what lets the published host port change
 * through a Portainer environment variable with no image rebuild
 * (TECHNICAL_ARCHITECTURE.md §3.1).
 */

const BASE = '/api/v1';

/** Outcome of one status check. Mirrors `trackledger.api.status.CheckState`. */
export type CheckState = 'ok' | 'degraded' | 'failed' | 'unknown';

export interface StatusCheck {
  name: string;
  state: CheckState;
  summary: string;
  detail: Record<string, unknown>;
}

export interface SystemStatus {
  state: CheckState;
  version: string;
  build_sha: string | null;
  checks: StatusCheck[];
}

export interface JobProgress {
  current: number | null;
  total: number | null;
  stage: string | null;
}

export interface JobEvent {
  event: string;
  at: string;
  detail: Record<string, unknown> | null;
}

export interface Job {
  job_id: string;
  kind: string;
  pool: string;
  state: string;
  attempts: number;
  max_attempts: number;
  progress: JobProgress;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  events: JobEvent[];
}

export interface BackendVersion {
  version: string;
  build_sha: string | null;
  component: string;
}

/** Job states from which a job will not transition again. */
export const TERMINAL_JOB_STATES = ['succeeded', 'failed', 'cancelled'] as const;

export function isTerminal(state: string): boolean {
  return (TERMINAL_JOB_STATES as readonly string[]).includes(state);
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly correlationId?: string,
  ) {
    super(message);
    this.name = 'ApiError';
  }
}

interface ErrorBody {
  code?: string;
  message?: string;
  correlation_id?: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: { accept: 'application/json', ...(init?.body ? { 'content-type': 'application/json' } : {}) },
    ...init,
  });

  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`;
    let correlationId: string | undefined;
    try {
      const body = (await response.json()) as ErrorBody;
      if (body.message) message = body.message;
      correlationId = body.correlation_id;
    } catch {
      // A non-JSON error body (a proxy error page, say) is still an error; the
      // HTTP status above is the useful part.
    }
    throw new ApiError(message, response.status, correlationId);
  }

  return (await response.json()) as T;
}

export const api = {
  systemStatus: () => request<SystemStatus>('/system/status'),
  backendVersion: () => request<BackendVersion>('/version'),
  job: (id: string) => request<Job>(`/jobs/${id}`),
  enqueueSyntheticJob: (steps: number, stepSeconds: number) =>
    request<{ job_id: string; state: string; pool: string }>('/system/jobs/synthetic', {
      method: 'POST',
      body: JSON.stringify({ steps, step_seconds: stepSeconds, pool: 'analysis' }),
    }),
};

/** Version of the web image itself, baked in at build time. */
export const webVersion = {
  version: __WEB_VERSION__,
  buildSha: __WEB_BUILD_SHA__,
};
