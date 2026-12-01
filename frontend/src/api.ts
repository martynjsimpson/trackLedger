/**
 * API client.
 *
 * Every request uses a **relative** `/api` path. That is a deployment
 * requirement, not a style choice: the web container proxies `/api` to the
 * backend over the private Compose network, so no hostname or port may be
 * compiled into the bundle. It is what lets the published host port change
 * through a Portainer variable with no image rebuild.
 */

const BASE = '/api/v1';

export type CheckState = 'ok' | 'degraded' | 'failed' | 'unknown';
export type MetricStateValue = 'ok' | 'not_analysed' | 'in_progress' | 'unavailable';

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

export interface Metric {
  key: string;
  label: string;
  state: MetricStateValue;
  count: number | null;
  detail: string | null;
  filter: string | null;
}

export interface LibraryInfo {
  id: string;
  name: string;
  root_path: string;
  quarantine_path: string;
  exclusions: string[];
}

export interface ScanSummary {
  id: string;
  mode: string;
  status: string;
  coverage_complete: boolean;
  files_seen: number;
  files_added: number;
  files_updated: number;
  files_unchanged: number;
  /** Inventoried without parsing. Added in 0.2.5 so the breakdown reconciles. */
  files_unsupported: number;
  /** Re-read because the format became supported, not because the file changed. */
  files_promoted: number;
  /** Files that could not be recorded. `errors` also counts unreadable directories. */
  files_failed: number;
  files_missing: number;
  errors: number;
  /** Why the scan failed, when it did. `errors` above is only a count. */
  error: string | null;
  started_at: string;
  finished_at: string | null;
  inaccessible_paths?: { path: string; error: string }[];
}

export interface Overview {
  library: LibraryInfo | null;
  last_scan: ScanSummary | null;
  metrics: Metric[];
}

export interface CatalogueFile {
  id: string;
  path: string;
  state: string;
  artist: string | null;
  title: string | null;
  album: string | null;
  genre: string | null;
  year: string | null;
  track_number: string | null;
  bpm: string | null;
  musical_key: string | null;
  has_tags: boolean;
  size_bytes: number | null;
  duration_seconds: number | null;
  bitrate_bps: number | null;
  bitrate_mode: string | null;
  /** How the bitrate was obtained. Sent with the bitrate so the number is
   * never shown without the means of reading it: an ALAC file's
   * container-declared rate is the decoded PCM rate, not what it stores. */
  bitrate_source: string | null;
  sample_rate_hz: number | null;
  channels: number | null;
  /** Classification by extension: audio_supported, audio_unsupported, ancillary, other. */
  kind: string;
  /** Detected container: mp3, flac or mp4. Null when nothing was parsed. */
  container: string | null;
  /** Detected codec family: mp3, flac, aac or alac. */
  audio_codec: string | null;
  /** The detailed descriptor as read, e.g. "mp3-mpeg1-layer3" or "aac-lc". */
  codec: string | null;
  /** Whether the codec encodes without loss. Null means unknown. */
  lossless: boolean | null;
  /** Bits per sample, for lossless codecs only. */
  bit_depth: number | null;
  parse_status: string | null;
  parse_error: string | null;
  sha256: string | null;
}

export interface FileDetail extends CatalogueFile {
  normalised_path: string;
  first_seen_at: string;
  raw_frames: { id: string; key: string; value?: string; kind?: string }[];
  tag_versions: string[];
  artwork: {
    sha256: string;
    mime_type: string | null;
    width: number | null;
    height: number | null;
    size_bytes: number;
    picture_type: number | null;
    description: string | null;
    /** id3-apic, flac-picture or mp4-covr. What a null picture type means
     * depends on it: an MP4 cover atom never carries one. */
    source: string | null;
    has_thumbnail: boolean;
    thumbnail_error: string | null;
  }[];
  revisions: {
    id: string;
    sha256: string;
    size_bytes: number;
    observed_at: string;
    parse_status: string;
    container: string | null;
    audio_codec: string | null;
    reader_version: string;
    is_current: boolean;
  }[];
}

export interface FilePage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  files: CatalogueFile[];
}

export interface Job {
  job_id: string;
  kind: string;
  pool: string;
  state: string;
  attempts: number;
  progress: { current: number | null; total: number | null; stage: string | null };
  /** Why the job failed, when it did. Null on every other state. */
  error: string | null;
  created_at: string;
  /** When the worker picked it up. Null while queued. */
  started_at: string | null;
  finished_at: string | null;
}

/**
 * The `music_mount` check's detail, as the probe reports it (CAT-01).
 *
 * Every field is optional because "unknown is a valid answer" (PRD §4): a bind
 * mount that is not itself a mount point has no `mountinfo` line, and saying so
 * is better than inventing a value.
 */
export interface MusicMountDetail {
  path?: string;
  access_mode?: string;
  mount_options?: string | null;
  device?: string | null;
  filesystem?: string | null;
  total_bytes?: number | null;
  free_bytes?: number | null;
  entry_count?: number | null;
}

export interface BrowseGroup {
  /** The normalised value, which is what the drill-down filters on. */
  value: string | null;
  /** The original spelling, for display. */
  label: string;
  files: number;
}

export interface BrowsePage {
  by: string;
  total: number;
  page: number;
  page_size: number;
  pages: number;
  groups: BrowseGroup[];
}

export interface BitrateBand {
  label: string;
  files: number;
}

export interface Distribution {
  /** Every extension inventoried, not only the analysed ones. `supported` and
   * `analysed` differ after an upgrade: a FLAC inventoried by an earlier
   * release is supported and not yet read. */
  formats: { extension: string; files: number; analysed: boolean; supported: boolean }[];
  /** Container and codec counted separately, because an extension is neither.
   * The M4A rows split into AAC and ALAC. */
  codecs: {
    container: string | null;
    codec: string | null;
    lossless: boolean | null;
    files: number;
    bit_depth_range: [number, number] | null;
  }[];
  /** Which codec `bitrate` below describes. Always "mp3": the 192 kbps
   * threshold is an MP3 threshold and is never applied across codecs. */
  bitrate_scope: string;
  bitrate: BitrateBand[];
  /** One distribution per lossy codec. There is deliberately no pooled
   * cross-codec distribution and no overall quality figure. */
  bitrate_by_codec: { codec: string; label: string; files: number; bands: BitrateBand[] }[];
}

export interface CatalogueFilter {
  /** Index signature so this can be handed straight to the query builder. */
  [key: string]: string | number | undefined;
  search?: string;
  state?: string;
  issue?: string;
  artist?: string;
  album?: string;
  /** Container: mp3, flac or mp4. Allowlisted server-side. */
  format?: string;
  /** Codec family: mp3, flac, aac or alac. Allowlisted server-side. */
  codec?: string;
  sort?: string;
  direction?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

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

  get isUnauthorised(): boolean {
    return this.status === 401;
  }
}

interface ErrorBody {
  code?: string;
  message?: string;
  correlation_id?: string;
  detail?: string | { msg?: string }[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    headers: {
      accept: 'application/json',
      ...(init?.body ? { 'content-type': 'application/json' } : {}),
    },
    ...init,
  });

  if (!response.ok) {
    let message = `Request failed with HTTP ${response.status}`;
    let correlationId: string | undefined;
    try {
      const body = (await response.json()) as ErrorBody;
      if (body.message) message = body.message;
      else if (typeof body.detail === 'string') message = body.detail;
      else if (Array.isArray(body.detail) && body.detail[0]?.msg) message = body.detail[0].msg;
      correlationId = body.correlation_id;
    } catch {
      // A non-JSON body (a proxy error page) is still an error; the status above is the useful part.
    }
    throw new ApiError(message, response.status, correlationId);
  }

  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

function query(filter: Record<string, unknown>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filter)) {
    // Only scalars become query parameters. Anything else would stringify to
    // "[object Object]" and be silently sent as a filter value.
    if (typeof value === 'string' && value !== '') params.set(key, value);
    else if (typeof value === 'number' || typeof value === 'boolean') params.set(key, String(value));
  }
  const rendered = params.toString();
  return rendered ? `?${rendered}` : '';
}

export const api = {
  session: () => request<{ authenticated: boolean; username?: string }>('/auth/session'),
  login: (username: string, password: string) =>
    request<{ authenticated: boolean; username: string }>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username, password }),
    }),
  logout: () => request<{ authenticated: boolean }>('/auth/logout', { method: 'POST' }),

  systemStatus: () => request<SystemStatus>('/system/status'),
  backendVersion: () => request<{ version: string; build_sha: string | null }>('/version'),

  overview: () => request<Overview>('/catalogue/overview'),
  files: (filter: CatalogueFilter) => request<FilePage>(`/catalogue/files${query(filter)}`),
  browse: (by: string, params: { search?: string; page?: number; page_size?: number }) =>
    request<BrowsePage>(`/catalogue/browse${query({ by, ...params })}`),
  distribution: () => request<Distribution>('/catalogue/distribution'),
  file: (id: string) => request<FileDetail>(`/catalogue/files/${id}`),
  selection: (
    filter: Pick<
      CatalogueFilter,
      'search' | 'state' | 'issue' | 'artist' | 'album' | 'format' | 'codec'
    >,
  ) =>
    request<{ count: number; truncated: boolean; file_ids: string[] }>('/catalogue/selection', {
      method: 'POST',
      body: JSON.stringify(filter),
    }),

  scans: () => request<{ scans: ScanSummary[] }>('/catalogue/scans'),
  startScan: (mode: 'incremental' | 'full') =>
    request<{ job_id: string; mode: string }>('/catalogue/scans', {
      method: 'POST',
      body: JSON.stringify({ mode }),
    }),

  jobs: () => request<{ jobs: Job[] }>('/jobs'),
  job: (id: string) => request<Job & { events: { event: string; at: string }[] }>(`/jobs/${id}`),
  cancelJob: (id: string) =>
    request<{ job_id: string; state: string }>(`/jobs/${id}/cancel`, { method: 'POST' }),
  retryJob: (id: string) =>
    request<{ job_id: string; retry_of: string; state: string }>(`/jobs/${id}/retry`, {
      method: 'POST',
    }),

  artworkUrl: (sha256: string, thumbnail = true) =>
    `${BASE}/catalogue/artwork/${sha256}?thumbnail=${String(thumbnail)}`,
};

export const webVersion = { version: __WEB_VERSION__, buildSha: __WEB_BUILD_SHA__ };
