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

/** The page, and its filters, that lists exactly what a workspace figure counted. */
export interface WorkspaceTarget {
  page:
    | 'catalogue' | 'duplicates' | 'proposals' | 'batch' | 'jobs' | 'naming' | 'metadata'
    | 'settings';
  filters: Record<string, string | boolean>;
}

export interface WorkspaceMeasure {
  /** Anything but `ok` carries no measurement; `in_progress` may carry the last one. */
  state: MetricStateValue;
  count: number | null;
  detail: string | null;
  opens: WorkspaceTarget | null;
}

export interface WorkspaceFigure extends WorkspaceMeasure {
  key: string;
  label: string;
  unit: 'file' | 'job' | 'proposal' | 'pair' | 'group' | 'change' | 'track' | 'artist';
}

export interface Stage {
  key: string;
  step: number;
  label: string;
  state: 'done' | 'left' | 'working' | 'waiting' | 'skipped';
  can_skip: boolean;
  /** Set only while waiting. */
  waiting_for: { stage: string | null; what: string; owner_can_act: boolean } | null;
  detail: string | null;
  opens: WorkspaceTarget | null;
  figures: (WorkspaceFigure & { keeps_open: boolean })[];
}

export interface Workspace {
  computed_at: string;
  stages: Stage[];
  next_step: {
    key: string;
    /** Null when there is nothing to do. */
    stage: string | null;
    title: string;
    reason: string;
    count: number | null;
    opens: WorkspaceTarget | null;
  };
  not_available: string;
  states: { key: string; label: string; figures: WorkspaceFigure[] }[];
  issues: { key: string; label: string; now: WorkspaceMeasure; projected: WorkspaceMeasure }[];
  approved_in_projection: number | null;
  verified: WorkspaceFigure;
}

export interface CatalogueFile {
  revision_id?: string | null;
  playable: boolean;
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
  /** Null for a file that is not readable audio. */
  quality?: Quality | null;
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

// -- metadata lookups (0.5) --------------------------------------------------

export type MetadataState =
  | 'matched'
  | 'ambiguous'
  | 'unmatched'
  | 'accepted'
  | 'none_right'
  | 'needs_another_look'
  | 'out_of_date'
  | 'not_looked_up';
export type MetadataStatus = 'matched' | 'ambiguous' | 'unmatched';

export interface MetadataProvider {
  key: string;
  name: string;
  enabled: boolean;
  changed_at: string | null;
}

/** AcoustID, which identifies a track by how it sounds. */
export interface SoundProvider extends MetadataProvider {
  /** Both keys are in the deployment settings. */
  configured: boolean;
  /** The names of the settings still to be set. */
  missing: string[];
  refused: { at: string; because: 'application_key' | 'user_key' | 'access' } | null;
}

/** The Cover Art Archive, which has its own switch. */
export interface CoverProvider extends MetadataProvider {
  refused: { at: string; because?: string } | null;
}

export interface MetadataSummary {
  provider: MetadataProvider;
  sound: SoundProvider;
  covers: CoverProvider;
  counts: Record<MetadataState, number>;
  /** The pending lookup job, if there is one. */
  lookup: {
    job_id: string;
    state: string;
    done: number | null;
    total: number | null;
    stage: string | null;
    question?: LookupQuestion;
  } | null;
}

export type LookupQuestion = 'recording' | 'album' | 'cover';

export type LookupRequest = { question?: LookupQuestion } & (
  | { scope: 'file'; file_id: string }
  | { scope: 'filter'; filter: CatalogueFilter }
  | { scope: 'state'; state: MetadataState | AlbumState | CoverState }
);

export interface LookupPreview {
  files: number;
  skipped: number;
  questions: number;
  seconds: number;
  /** Album lookups only: tracks that need no request. */
  no_request: number;
  /** Null when identifying by sound will not be used. */
  sound: { unanalysed: number } | null;
}

export interface MetadataFile {
  file_id: string;
  revision_id: string;
  relative_path: string;
  playable: boolean;
  artist: string | null;
  title: string | null;
  album: string | null;
  duration_seconds: number | null;
  container: string | null;
  audio_codec: string | null;
  codec: string | null;
  lossless: boolean | null;
  bitrate_bps: number | null;
  bitrate_mode: string | null;
  bit_depth: number | null;
  sample_rate_hz: number | null;
  state: MetadataState;
  reason: string | null;
  looked_up_at: string | null;
  best: { title: string; artist: string; version: string | null } | null;
}

export type ReviewGroup =
  | 'strong'
  | 'check_artist'
  | 'ambiguous'
  | 'unmatched'
  | 'needs_another_look'
  | 'changes_to_approve'
  | 'settled'
  | 'none_right'
  | 'not_looked_up';

export type Strength = 'named' | 'agrees' | 'partly';

export interface RuleRef {
  rule_key: string;
  name: string;
}

export interface ReviewSummary {
  counts: Record<ReviewGroup, number>;
  /** The settled and to-approve counts wait for a simulation. */
  behind: boolean;
}

export interface ReviewFilter {
  group?: ReviewGroup;
  /** Where the track stands, as the Overview counts it. */
  state?: string;
  /** Tracks still to be identified by how they sound. */
  sound?: 'to_ask';
  strength?: Strength;
  source?: MetadataCandidate['source'];
  field?: MatchField;
  compared?: MatchOffer['compared'];
  problem?: ProblemKind | 'missing';
  folder?: string;
  recording_id?: string;
  /** "owner", or a rule's key. */
  accepted_by?: string;
  search?: string;
}

export interface ReviewFile extends MetadataFile {
  group: ReviewGroup;
  strength: Strength | null;
  accepted_by: { kind: 'owner' } | ({ kind: 'rule' } & RuleRef) | null;
}

export interface ReviewRecordingPage {
  total: number;
  page: number;
  pages: number;
  recordings: {
    recording_id: string;
    title: string;
    artist: string;
    version: string | null;
    url: string;
    tracks: number;
  }[];
}

export interface ReviewFilePage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  /** How many of these a bulk acceptance would take. */
  acceptable: number;
  files: ReviewFile[];
}

export type Agreement = 'agrees' | 'partly' | 'differs' | 'unknown';

export interface MetadataCandidate {
  recording_id: string;
  title: string;
  version: string | null;
  /** The whole credit as one string. */
  artist: string;
  length_ms: number | null;
  isrcs: string[];
  releases: {
    id: string;
    title: string;
    date?: string | null;
    primary_type?: string | null;
    secondary_types?: string[] | null;
  }[];
  source: 'recording_id' | 'isrc' | 'search' | 'sound' | 'manual';
  /** AcoustID named this recording; absent from searches stored before 0.5.6. */
  heard?: boolean;
  comparison: Record<'artist' | 'title' | 'version' | 'duration', Agreement>;
  fetched_at: string;
  url: string;
  artist_credit?: { name: string; joinphrase: string }[];
  rejected: boolean;
  /** What accepting would offer for the two fields a match can set. */
  offer: Record<MatchField, MatchOffer>;
}

export type MatchField = 'artist' | 'title';

export interface MatchOffer {
  value: string;
  compared: 'blank' | 'same' | 'spelling' | 'different';
  /** What an approved change will put in the blank field. */
  approved: string | null;
}

export type TagField =
  | MatchField
  | 'genre'
  | 'bpm'
  | 'musical_key'
  | 'comment'
  | 'album'
  | 'album_artist'
  | 'year'
  | 'track_number'
  | 'disc_number';

export interface MetadataAnswers {
  match: {
    /** Null: a rule accepted it, and there is nothing of the owner's to undo. */
    id: string | null;
    rule?: RuleRef | null;
    /** Null: none of the candidates is right. */
    recording_id: string | null;
    title: string | null;
    artist: string | null;
    fields: { field: MatchField; value: string; replace: boolean }[];
    decided_at: string;
    needs_look: boolean;
  } | null;
  rejected: {
    id: string;
    recording_id: string;
    title: string | null;
    artist: string | null;
  }[];
  fields: Partial<
    Record<
      TagField,
      { id: string; locked: boolean; value: string | null; decided_at: string; needs_look: boolean }
    >
  >;
}

export type MetadataAnswer =
  | { answer: 'accept'; recording_id: string; fields: Partial<Record<MatchField, 'fill' | 'replace'>> }
  | { answer: 'reject'; recording_id: string }
  | { answer: 'none' }
  | { answer: 'value'; field: TagField; value: string }
  | { answer: 'lock'; field: TagField }
  | { answer: 'album'; release_id: string }
  | { answer: 'no_album' }
  | { answer: 'cover'; choice: 'use'; release_id: string; asset_sha256: string }
  | { answer: 'cover'; choice: 'keep' | 'remove' };

export interface AcceptPreview {
  id: string;
  matched: number;
  eligible: number;
  left_out: number;
  rule_suggestion: (RuleDraft & { kind: RuleKind }) | null;
  respelled: Record<MatchField, number>;
  exceptions: CodeCount[];
  expires_at: string;
}

export interface AcceptPreviewPage {
  total: number;
  page: number;
  pages: number;
  items: {
    file_id: string;
    relative_path: string;
    artist: string | null;
    new_artist: string | null;
    title: string | null;
    new_title: string | null;
    strength: Strength;
    left_out: boolean;
  }[];
}

export type LeftOut = Pick<AcceptPreview, 'id' | 'matched' | 'eligible' | 'left_out'>;

// -- saved rules and searches by hand (0.5.5) --------------------------------

export type RuleKind = 'accept_match' | 'accept_album' | 'keep_value';

export interface RuleDraft {
  kind: RuleKind;
  /** Null: the whole library. */
  folder: string | null;
  settings: { strengths?: Strength[]; respell?: MatchField[]; field?: TagField };
}

export interface Rule extends RuleDraft, RuleRef {
  sentence: string;
  decided_at: string;
  covers: number;
  history: RuleVersion[];
}

export interface RuleVersion extends RuleDraft {
  name: string;
  sentence: string;
  decided_at: string;
  revoked_at: string | null;
  revoke_reason: 'replaced' | 'owner_revoked' | null;
}

export interface Rules {
  rules: Rule[];
  revoked: (RuleVersion & { rule_key: string })[];
}

export interface RulePreview {
  digest: string;
  sentence: string;
  covers: number;
  approvals_ending: number;
}

export interface RevokePreview {
  digest: string;
  /** Whose accepted match, and whose accepted album, goes back to waiting. */
  tracks: number;
  albums: number;
  approvals_ending: number;
}

export interface ManualSearch {
  id: string;
  kind: 'words' | 'recording' | 'sound';
  artist: string | null;
  title: string | null;
  recording_id: string | null;
  status: 'waiting' | 'done' | 'failed' | 'stopped';
  reason_text: string | null;
  /** MusicBrainz answered with another ID than the one asked for. */
  joined: boolean;
  candidates: MetadataCandidate[];
}

export type SearchByHand =
  | { artist: string; title: string }
  | { recording: string }
  | { sound: true };

// -- albums (0.5.2) ----------------------------------------------------------

export type AlbumState =
  | 'to_find'
  | 'clear'
  | 'review'
  | 'unresolved'
  | 'copy_offers'
  | 'chosen'
  | 'left_blank'
  | 'has_album'
  | 'needs_another_look'
  | 'out_of_date';

export type ReleaseField = 'album' | 'album_artist' | 'year' | 'track_number' | 'disc_number';

export interface Release {
  release_id: string;
  title: string;
  credit: string | null;
  date: string | null;
  country: string | null;
  format: string | null;
  status: string | null;
  primary_type: string | null;
  secondary_types: string[];
  disc: number | null;
  track: number | null;
  url: string;
  /** What choosing it would put in each field; null where that is not known. */
  offer: Record<ReleaseField, { value: string | null; compared: MatchOffer['compared'] | null }>;
}

export interface AlbumSummary {
  counts: Record<AlbumState, number>;
}

export interface AlbumRow {
  file_id: string;
  relative_path: string;
  artist: string | null;
  title: string | null;
  album: string | null;
  state: AlbumState;
  reason_text: string | null;
  suggestion: Release | null;
  /** Set only when a copy offers the album. */
  proposal_id: string | null;
}

export interface AlbumPage {
  total: number;
  page: number;
  pages: number;
  files: AlbumRow[];
}

export interface AlbumDetail {
  state: AlbumState;
  reason_text: string | null;
  suggestion: Release | null;
  alternatives: Release[];
  release_count: number;
  proposal_id: string | null;
  answer: {
    id: string | null;
    rule?: RuleRef | null;
    answer: 'album' | 'no_album';
    release: Release | null;
    decided_at: string;
    needs_look: boolean;
  } | null;
}

export interface AlbumPreviewPage {
  total: number;
  page: number;
  pages: number;
  items: {
    file_id: string;
    relative_path: string;
    artist: string | null;
    title: string | null;
    album: string | null;
    release: Release;
  }[];
}

// -- covers (0.6.0) ----------------------------------------------------------

export type CoverState =
  | 'to_find'
  | 'ready'
  | 'not_found'
  | 'failed'
  | 'copy_offers'
  | 'has_cover'
  | 'answered'
  | 'needs_another_look';

export interface CoverImageRef {
  asset_sha256: string;
  width: number | null;
  height: number | null;
}

export interface CoverRelease {
  id: string;
  title: string;
  credit: string | null;
  url: string;
}

export interface CoverSummary {
  counts: Record<CoverState, number>;
  /** Tracks with no picture and no chosen release, so nothing is looked for. */
  no_release: number;
}

export interface CoverRow {
  file_id: string;
  revision_id: string;
  relative_path: string;
  artist: string | null;
  title: string | null;
  state: CoverState;
  release: CoverRelease | null;
  /** The image found for the chosen release. */
  cover: CoverImageRef | null;
  reason_text: string | null;
  proposal_id: string | null;
}

export interface CoverPage {
  total: number;
  page: number;
  pages: number;
  files: CoverRow[];
}

export interface CoverDetail {
  /** Null while no release is chosen. */
  state: CoverState | null;
  front: 'none' | 'one' | 'other_only' | 'unclear';
  pictures: {
    asset_sha256: string | null;
    width: number | null;
    height: number | null;
    front: boolean;
  }[];
  release: CoverRelease | null;
  sure: string | null;
  found: (CoverImageRef & { size_bytes: number; fetched_at: string }) | null;
  reason_text: string | null;
  answer: {
    id: string;
    choice: 'use' | 'keep' | 'remove';
    current: boolean;
    /** Why it is not in use; null while it is. */
    why: 'file_changed' | 'release_changed' | null;
  } | null;
  can: { use: boolean; keep: boolean; remove: boolean };
  proposal_id: string | null;
}

export interface CoverPreviewPage {
  total: number;
  page: number;
  pages: number;
  items: {
    file_id: string;
    relative_path: string;
    artist: string | null;
    title: string | null;
    release: CoverRelease;
    cover: CoverImageRef;
    left_out: boolean;
  }[];
}

// -- measured from the audio (0.6.1) ------------------------------------------

export type MeasureState =
  | 'not_measured' | 'clear' | 'check' | 'unknown' | 'failed' | 'unavailable';

export interface Reading {
  state: MeasureState;
  /** Standard notation for a key, never Camelot or Open Key. */
  value: string | null;
  level: 'clear' | 'check' | null;
  /** Tempo only. */
  half?: string | null;
  double?: string | null;
  /** Key only. */
  related?: string | null;
  reason: string | null;
  reason_text: string | null;
  /** The part measured: where it starts and how long it is, in seconds. */
  from: number | null;
  seconds: number | null;
  algorithm: string | null;
  version: string | null;
  program: string | null;
}

export interface Readings {
  tempo: Reading | null;
  key: Reading | null;
}

export type MeasureWhat = 'missing' | 'tagged' | 'quality' | 'all';

// -- signs of poor audio (0.6.2) ----------------------------------------------

export type SignState = 'sign' | 'none' | 'unknown' | 'failed' | 'unavailable' | 'not_checked';

export interface QualityReading {
  /** A measured bandwidth has no sign to give, and says `reading`. */
  state: SignState | 'reading';
  /** Hz for bandwidth and where the high sound stops, a number of flat peaks for clipping. */
  value: string | null;
  /** Empty where nothing was measured. */
  detail: {
    drop?: number;
    gaps?: number;
    stops_at?: number;
    peak?: number;
    flat_peaks?: number;
    from?: number;
    seconds?: number;
  };
  reason: string | null;
  reason_text: string | null;
  algorithm: string | null;
  version: string | null;
  measured_at: string | null;
}

export interface Quality {
  bandwidth: QualityReading;
  clipping: QualityReading;
  /** Null for a lossy file, which has no such reading. */
  transcode: QualityReading | null;
}

export type SignName = 'clipping' | 'transcode';

/** In files. */
export type SignCounts = Record<SignState, number> & { total: number };

/** A lossy source is never said to be found, so it has nothing to count as a sign. */
export type HighSoundCounts = Omit<SignCounts, 'sign'>;

export interface AudioSummary {
  quality: {
    available: boolean;
    detail: string | null;
    /** Files still to be checked. */
    to_check: number;
    seconds: number | null;
    clipping: SignCounts;
    transcode: HighSoundCounts;
  };
  programs: Record<'tempo' | 'key', { available: boolean; detail: string | null }>;
  /** Tracks; one can be counted twice, once for tempo and once for key. */
  counts: Record<MeasureState, number>;
  to_measure: number;
  /** Null until enough tracks have been timed. */
  seconds: number | null;
  job: {
    job_id: string;
    state: string;
    what: MeasureWhat;
    current: number | null;
    total: number | null;
    stage: string | null;
  } | null;
  tagged: {
    tracks: number;
    compared: number;
    tempo: { same: number; half_or_double: number; different: number; unknown: number };
    key: { same: number; related: number; different: number; unknown: number };
  };
}

export interface AudioTrack extends Readings {
  file_id: string;
  revision_id: string;
  relative_path: string;
  artist: string | null;
  title: string | null;
  /** The tags, shown where that field was not measured. */
  bpm: string | null;
  musical_key: string | null;
}

export interface AudioTrackPage {
  total: number;
  page: number;
  pages: number;
  files: AudioTrack[];
}

export interface MetadataDetail {
  /** Null or absent when the track has no readings. */
  measured?: Readings | null;
  revision_id: string | null;
  answers: MetadataAnswers;
  file: MetadataFile;
  state: MetadataState;
  status: MetadataStatus | null;
  reason: string | null;
  looked_up_at: string | null;
  current: Record<TagField, string | null> & { duration_seconds: number | null };
  asked: { artist: string | null; title: string | null; duration_seconds: number | null } | null;
  candidates: MetadataCandidate[];
  album: AlbumDetail | null;
  /** Null for a file that is missing or not supported audio. */
  cover: CoverDetail | null;
  problems: MetadataProblem[];
  search?: ManualSearch | null;
  /** How identifying by sound went in the lookup; null when it was not asked. */
  sound:
    | 'heard' | 'nothing' | 'no_fingerprint' | 'refused' | 'unavailable' | 'unusable'
    | null;
}

export type ProblemKind = 'placeholder' | 'malformed' | 'conflicting' | 'spelled' | 'credit';

export interface MetadataProblem {
  field: string;
  kind: ProblemKind;
  reason: string;
  reason_text: string;
  value: string | null;
  other: string | null;
  other_file_id: string | null;
  /** Filled for another spelling of an artist: none, when no accepted match settles it. */
  artists: (ArtistRef & { name: string })[];
}

export interface ProblemSummary {
  /** In tracks. */
  kinds: Record<ProblemKind, { now: number; once_approved: number }>;
  simulated_at: string | null;
  behind: boolean;
}

export type ProblemView = 'now' | 'approved';

export interface ProblemPage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  files: {
    file_id: string;
    relative_path: string;
    artist: string | null;
    title: string | null;
    problems: MetadataProblem[];
  }[];
}

export interface CreditFormat {
  mode: 'feat_in_title' | 'keep';
  version: number;
  approvals_resting: number;
}

/** Which state of the catalogue is shown: what is on disk, or a projection. */
export type CatalogueView = 'observed' | 'approved' | 'all_proposed';

export interface ProjectedChange {
  field: string;
  observed: string | null;
  projected: string | null;
  action_id: string;
  approved: boolean;
}

export interface ListedFile extends CatalogueFile {
  projected_changes?: ProjectedChange[];
}

export interface FilePage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  view?: CatalogueView;
  files: ListedFile[];
}

export interface ProjectionMetric {
  key: string;
  label: string;
  observed: number;
  approved: number;
  all_proposed: number;
  filter: string | null;
}

export interface LibraryProjection {
  simulated: boolean;
  last_run_finished_at: string | null;
  metrics: ProjectionMetric[];
  approved: {
    applied: number;
    files_affected: number;
    needs_revalidation: number;
    contested: number;
    waiting: number;
  };
  all_proposed: {
    applied: number;
    files_affected: number;
    out_of_date: number;
    conflicting: number;
  };
  rejected: number;
}

export interface FileProjection {
  file_id: string;
  path: string;
  state: {
    observed: string;
    approved: string;
    all_proposed: string;
    approved_action_id: string | null;
    proposed_action_id: string | null;
  };
  fields: {
    field: string;
    observed: string | null;
    approved: string | null;
    all_proposed: string | null;
    approved_action_id: string | null;
    proposed_action_id: string | null;
  }[];
  not_applied: {
    action_id: string;
    type: ActionType;
    facet: string;
    changes: ProposalChange[];
    decision: Verdict | null;
    reason: string;
    message: string;
  }[];
  waiting: { action_id: string; count: number }[];
}

/** Why a job failed. Sent for failed jobs only. */
export interface JobFailure {
  working_on: string;
  /** Null when it failed before reporting any progress. */
  reached: string | null;
  error: string;
  /** Several lines, meant to be copied word for word. */
  text: string;
}

export interface JobActivity extends Pick<Job,'job_id'|'kind'|'state'|'started_at'|'finished_at'|'subject'|'error'|'failure'> {
  mode: string | null;
  coverage: boolean | null;
  result: string | null;
  progress_stage: string | null;
  progress_current: number | null;
  progress_total: number | null;
  controllable: boolean;
  errors: number | null;
  inaccessible_paths: {path: string; error: string}[] | null;
}
export interface Job {
  subject?: { file_id: string; revision_id: string; path: string | null; current_path: boolean } | null;
  job_id: string;
  kind: string;
  pool: string;
  state: string;
  attempts: number;
  progress: { current: number | null; total: number | null; stage: string | null };
  /** Why the job failed, when it did. Null on every other state. */
  error: string | null;
  failure?: JobFailure | null;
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
  /** A sign and how it stands, such as `clipping:sign`. */
  quality?: string;
  /** Omitted means observed. */
  view?: CatalogueView;
  sort?: string;
  direction?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}


// ---------------------------------------------------------------------------
// Duplicate discovery and review (release 0.3)
// ---------------------------------------------------------------------------

/**
 * What a relation or classification *claims*, served by the API rather than
 * restated here.
 *
 * Deliberately not a lookup table in this file. The semantics of "identical
 * bytes" versus "probably the same recording" are the heart of the release,
 * and a second copy of them in the browser is a second copy to drift. The
 * backend sends the label, the claim and the caution with every count.
 */
export interface EvidenceMeaning {
  label?: string;
  claim?: string;
  caution?: string;
}

export type GroupRelation = 'bytes' | 'payload' | 'decoded';
export type EdgeClassification = 'probable_recording' | 'related_candidate' | 'text_candidate';
export type Disposition = 'keeper' | 'retain' | 'unwanted';
export type KeeperOutcomeValue = 'recommended' | 'unresolved' | 'no_valid_file';

export interface KeeperSummary {
  path?: string | null;
  outcome: KeeperOutcomeValue;
  recommended_file_id: string | null;
  reason_code: string;
  summary: string | null;
}

export interface DuplicateGroupRow {
  group_key: string;
  /** One of {@link GroupRelation}. Typed as a string because the server is the
   * authority on the set, and a client-side union that drifts would silently
   * stop matching. */
  relation: string;
  relation_version: string;
  comparison_domain: string;
  meaning: EvidenceMeaning;
  member_count: number;
  total_bytes: number;
  first_seen_at: string;
  updated_at: string;
  recommendation: KeeperSummary | null;
  decided_members: number;
  /** Members whose decision was made against a revision that has since changed. */
  stale_decisions: number;
  needs_review: boolean;
  /** The wider identical-audio group that already settles this one. */
  settled_by: string | null;
}

export interface GroupPage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  groups: DuplicateGroupRow[];
}

export interface MemberEvidence {
  mechanism: string;
  status: 'ok' | 'unsupported' | 'unavailable' | 'failed';
  value: string | null;
  comparison_domain: string;
  algorithm: string;
  algorithm_version: string;
  computed_at: string;
  duration_ms: number | null;
  detail: Record<string, unknown>;
}

export interface GroupMember {
  /** Null for a file that is not readable audio. */
  quality?: Quality | null;
  playable: boolean;
  file_id: string;
  revision_id: string;
  path: string;
  size_bytes: number;
  sha256: string;
  parse_status: string;
  valid: boolean;
  container: string | null;
  audio_codec: string | null;
  lossless: boolean | null;
  bit_depth: number | null;
  bitrate_bps: number | null;
  /** Never rendered without this. An ALAC file's declared rate is the decoded
   * PCM rate, so the number alone misleads. */
  bitrate_source: string | null;
  sample_rate_hz: number | null;
  channels: number | null;
  duration_seconds: number | null;
  tags: Record<string, string | null>;
  artwork: {
    sha256: string;
    width: number | null;
    height: number | null;
    size_bytes: number;
    mime_type: string | null;
    picture_type: number | null;
    source: string | null;
  }[];
  evidence: MemberEvidence[];
  disposition: Disposition | null;
  decision_is_stale: boolean;
}

export interface InheritanceRow {
  id: string;
  field: string;
  target_file_id: string;
  source_file_id: string;
  proposed_value: string | null;
  proposed_asset_sha256: string | null;
  conflict: boolean;
  conflicting_values: { value: string; sources: string[] }[];
  rationale: string | null;
  intent: 'proposed' | 'accepted';
  /** False when the answer no longer matches this group; it is kept, not asked again. */
  applies: boolean;
}

export interface DeclinedValue {
  field: string;
  /** Null for artwork, which is identified by `asset_sha256`. */
  value: string | null;
  asset_sha256: string | null;
  /** Every recorded decline of this value; taking it back needs them all. */
  ids: string[];
  declined_at: string;
}

export interface GroupDetail {
  group_key: string;
  relation: string;
  meaning: EvidenceMeaning;
  member_count: number;
  members: GroupMember[];
  recommendation: (KeeperSummary & {
    explanation: Record<string, unknown>;
    computed_at: string;
  }) | null;
  stale_decisions: string[];
  settled_by: string | null;
  inheritance: InheritanceRow[];
  declined: DeclinedValue[];
  decision_history: {
    id: string;
    file_id: string;
    revision_id: string;
    disposition: Disposition;
    source: string;
    rationale: string | null;
    decided_at: string;
    revoked_at: string | null;
    revoke_reason: string | null;
  }[];
}

export interface PairSide {
  /** Null for a file that is not readable audio. */
  quality?: Quality | null;
  playable: boolean;
  codec: string | null;
  bitrate_mode: string | null;
  bit_depth: number | null;
  sample_rate_hz: number | null;
  file_id: string;
  revision_id: string;
  path: string;
  duration_seconds: number | null;
  container: string | null;
  audio_codec: string | null;
  bitrate_bps: number | null;
  bitrate_source: string | null;
  lossless: boolean | null;
  artist: string | null;
  title: string | null;
  album: string | null;
}

export interface RecordingRules {
  audio: boolean;
  tags: boolean;
  similarity: number;
  coverage: number;
  duration: number;
  leading: number;
  trailing: number;
}
export interface RulePreview {
  audio: number;
  tags: number;
  review: number;
  manual: number;
  pending: number;
  withdraw: number;
  examples: [number, string, string, string][];
}
export interface CandidatePair {
  verification?: {
    explanation: string;
    leading?: number;
    trailing?: number;
    duration?: number;
    weakest_at?: number;
    weakest_b_at?: number;
  } | null;
  id: string;
  method: string;
  method_version: string;
  /** One of {@link EdgeClassification}. See the note on `relation` above. */
  classification: string;
  meaning: EvidenceMeaning;
  /** Evidence, not a probability, and labelled as such wherever it is shown. */
  score: number | null;
  evidence: Record<string, unknown>;
  a: PairSide | null;
  b: PairSide | null;
  decision: {
    automatic?: boolean;
    verdict: 'distinct' | 'equivalent';
    rationale: string | null;
    decided_at: string;
  } | null;
  review_group_key: string;
  first_seen_at: string;
}
export interface PairPage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  pairs: CandidatePair[];
}

export interface DuplicateSummary {
  groups: {
    total: number;
    by_relation: Record<string, number>;
    reviewed: number;
    awaiting_review: number;
  };
  candidate_pairs: { total: number; by_classification: Record<string, number> };
  files: {
    in_equality_groups: number;
    with_any_evidence: number;
    redundant_copies_in_equality_groups: number;
  };
  recommendations: Record<string, number>;
  decisions: {
    dispositions: Record<string, number>;
    pair_verdicts: Record<string, number>;
  };
  meanings: {
    relations: Record<string, EvidenceMeaning>;
    classifications: Record<string, EvidenceMeaning>;
  };
}

export interface MechanismCoverage {
  mechanism: string;
  label: string;
  establishes: string;
  needs: string;
  available: boolean;
  unavailable_reason: string | null;
  eligible_files: number;
  with_evidence: number;
  /** Never conflated with "found nothing": nothing has looked at these. */
  not_yet_analysed: number;
  not_applicable: number;
  unavailable: number;
  failed: number;
  algorithms: Record<string, string> | null;
}

export interface AnalysisRunSummary {
  id: string;
  mode: string;
  status: string;
  mechanisms: string[];
  /** False when a cap fired, a program was missing or a file failed. */
  coverage_complete: boolean;
  files_considered: number;
  evidence_computed: number;
  evidence_reused: number;
  evidence_unsupported: number;
  evidence_unavailable: number;
  evidence_failed: number;
  groups_built: number;
  candidate_pairs_examined: number;
  pairs_recorded: number;
  blocks_capped: number;
  pairs_capped: boolean;
  started_at: string;
  finished_at: string | null;
  error: string | null;
  detail: Record<string, unknown>;
}

export interface AnalysisStatus {
  library_id: string;
  eligible_files: number;
  capabilities: {
    programs: { name: string; status: string; version: string | null; detail: string | null }[];
    capabilities: Record<string, { available: boolean; detail: string | null }>;
  };
  mechanisms: MechanismCoverage[];
  last_analysis: AnalysisRunSummary | null;
  last_scan: {
    id: string;
    mode: string;
    status: string;
    finished_at: string | null;
    files_seen: number;
  } | null;
  /** The catalogue changed since it was analysed. Not an error; a caveat. */
  analysis_is_stale: boolean;
  current_operation: { kind: string; job_id: string | null; acquired_at: string } | null;
}

export interface BulkPreview {
  dry_run: boolean;
  groups_requested: number;
  groups_to_apply?: number;
  groups_applied?: number;
  files_affected?: number;
  copies_to_mark_unwanted?: number;
  preview?: {
    group_key: string;
    keeper_file_id: string;
    unwanted_file_ids: string[];
    members: number;
    reason: string | null;
  }[];
  applied?: string[];
  exceptions: { group_key: string; reason: string }[];
}

export interface GroupFilter {
  [key: string]: string | number | undefined;
  relation?: string;
  decision_status?: string;
  recommendation?: string;
  min_members?: number;
  sort?: string;
  direction?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

// -- artists (0.5.4) ---------------------------------------------------------

export interface ArtistRef {
  provider: string;
  artist_id: string;
}

export type ArtistState = 'several_spellings' | 'new_spelling' | 'chosen' | 'all';

export interface ArtistSummary {
  counts: Record<ArtistState, number>;
  /** Null until a simulation has listed the artists. */
  simulated_at: string | null;
  behind: boolean;
}

export interface ArtistRow extends ArtistRef {
  /** The chosen name, else the provider's. */
  name: string;
  provider_name: string;
  disambiguation: string | null;
  url: string;
  tracks: number;
  spellings: number;
  new_spellings: number;
  shares_name: boolean;
  mapping: { id: string; name: string; decided_at: string } | null;
}

export interface ArtistPage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  artists: ArtistRow[];
}

export interface ArtistChoice {
  name: string;
  change: string[];
  keep: string[];
  unmatched: string[];
}

export interface ArtistMapping extends ArtistChoice {
  id: string;
  decided_at: string;
}

export type SpellingChoice = 'change' | 'keep';

export interface ArtistSpelling {
  spelling: string;
  tracks: number;
  sources: ('file' | 'credit' | 'provider')[];
  /** What the mapping does with it. Null when there is none. */
  action: 'name' | SpellingChoice | 'new' | null;
  default: SpellingChoice;
}

export interface ArtistDetail extends ArtistRef {
  name: string;
  provider_name: string;
  disambiguation: string | null;
  url: string;
  tracks: number;
  not_found: number;
  shares_name: boolean;
  spellings: ArtistSpelling[];
  unmatched: { spelling: string; tracks: number; chosen: boolean; shared: boolean }[];
  mapping: ArtistMapping | null;
  history: (ArtistMapping & {
    revoked_at: string | null;
    revoke_reason: 'owner_revoked' | 'replaced' | null;
  })[];
  simulated_at: string | null;
  behind: boolean;
}

export interface ArtistTrack {
  file_id: string;
  relative_path: string;
  artist: string | null;
  title: string | null;
  album_artist: string | null;
  /** Empty when the artist's name was not found in the tags. */
  spellings: string[];
  match: { recording_id: string; title: string; credit: string; url: string } | null;
}

export interface ArtistTrackPage {
  total: number;
  page: number;
  page_size: number;
  pages: number;
  tracks: ArtistTrack[];
}

export interface ArtistPreview {
  name: string;
  tracks: number;
  spellings: { spelling: string; tracks: number; action: 'name' | SpellingChoice | 'new' }[];
  to_change: number;
  to_change_unmatched: number;
  kept: number;
  not_found: number;
  unmatched: { spelling: string; tracks: number }[];
  approvals_replaced: number;
  /** Sent back on saving, which is refused if the tracks have changed. */
  seen: string;
}

const artistPath = ({ provider, artist_id }: ArtistRef) =>
  `/metadata/artists/${provider}/${artist_id}`;

// ---------------------------------------------------------------------------
// Simulation and proposal review (releases 0.4 and 0.4.1)
// ---------------------------------------------------------------------------

export type ActionType = 'quarantine_file' | 'set_tag_fields' | 'set_artwork' | 'move_file';
export type EvidenceClass = 'bytes' | 'payload' | 'decoded' | 'owner_confirmed' | 'rule_accepted'
  | 'metadata_match' | 'owner_typed' | 'credit_format' | 'artist_mapping' | 'path_template'
  | 'measured' | 'measured_check';
export type Confidence = 'proven' | 'confirmed' | 'rule_accepted' | 'measured';
export type Verdict = 'approved' | 'rejected';
export type BulkVerb = 'approve' | 'reject' | 'revoke';
export type ProposalGroupBy = 'type' | 'evidence_class' | 'confidence' | 'status' | 'facet';

export interface SimulationRun {
  id: string;
  job_id: string | null;
  status: 'running' | 'completed' | 'cancelled' | 'failed';
  error: string | null;
  started_at: string;
  finished_at: string | null;
  counters: {
    proposals_current: number;
    sets_considered: number;
    sets_held: number;
    approvals_ended?: number;
  };
  held: { reason: string; message: string; count: number; examples: string[] }[];
  path_proposals: { produced: boolean; reason: string };
}

export interface ProposalSummary {
  by_type: Record<string, number>;
  by_status: { proposed: number; stale: number };
  by_decision: { undecided: number; approved: number; rejected: number };
  contested: number;
  conflicts: Record<string, number>;
  conflicting_proposals: number;
  files_affected: number;
  last_run: SimulationRun | null;
  inputs_changed: string[];
  needs_revalidation: number;
  approval_ended: number;
  waiting: number;
  /** Moves are counted apart; no figure above includes them (ADR-0095). */
  moves: {
    proposed: number;
    undecided: number;
    approved: number;
    rejected: number;
    lapsed: number;
    approval_ended: number;
  };
}

export interface ProposalDecision {
  id: string;
  verdict: Verdict;
  source: string;
  note: string | null;
  decided_at: string;
  revoked_at?: string | null;
  revoke_reason?: string | null;
}

export interface ProposalChange {
  field: string;
  before: string | null;
  after: string | null;
  /** Artwork only: the pictures that stay in the file. */
  others?: number;
}

export interface ProposalFile {
  file_id: string;
  revision_id: string;
  path: string;
}

export interface Proposal {
  id: string;
  type: ActionType;
  facet: string;
  status: 'proposed' | 'stale';
  stale_reason: string | null;
  evidence_class: EvidenceClass;
  confidence: Confidence;
  changes: ProposalChange[];
  reasons: { code: string; message: string }[];
  target: ProposalFile;
  counterpart: ProposalFile;
  conflict_count: number;
  dependency_count: number;
  undecided_dependency_count: number;
  source_changed: boolean;
  decision: ProposalDecision | null;
  blocked: string | null;
  blocked_message: string | null;
  /** The tag each new value goes into. */
  written_as?: Record<string, string>;
  contested: boolean;
  /** Approved, but something it rests on has changed. */
  needs_revalidation: boolean;
  waiting_count: number;
}

export interface RelatedProposal {
  id: string;
  type: ActionType;
  facet: string;
  status: string;
  reason: string;
  changes: ProposalChange[];
  target_path: string;
  decision: Verdict | null;
  applies: boolean;
}

export interface CompetingProposal {
  id: string;
  is_this: boolean;
  type: ActionType;
  facet: string;
  status: string;
  changes: ProposalChange[];
  target_path: string;
  counterpart_path: string;
  opposes: boolean;
  decision: ProposalDecision | null;
}

export interface PreviousDecision extends ProposalDecision {
  action_id: string;
  changes: ProposalChange[];
  status: string;
}

export interface ProposalDetail extends Proposal {
  evidence?: { match?: { url: string; release?: { title: string; url: string } } };
  predecessors: RelatedProposal[];
  successors: RelatedProposal[];
  conflicts: { kind: string; key: string; message: string; competing: CompetingProposal[] }[];
  decision_history: ProposalDecision[];
  previous_decisions: PreviousDecision[];
}

/** Where a current proposal has got to. Each is at exactly one of these, or rejected. */
export type ProposalStage = 'ready_to_approve' | 'needs_choice' | 'approved_ready' | 'held_up'
  | 'to_check';

export interface ProposalFilter {
  [key: string]: string | number | boolean | undefined;
  status?: 'proposed' | 'stale';
  decision?: string;
  type?: string;
  evidence_class?: string;
  confidence?: string;
  facet?: string;
  has_conflict?: boolean;
  needs_revalidation?: boolean;
  approval_ended?: boolean;
  waiting?: boolean;
  stage?: ProposalStage;
  sort?: string;
  direction?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

export interface ProposalGroup {
  key: string;
  label: string;
  count: number;
  files_affected: number;
  conflicting: number;
}

export interface BulkSelection {
  verb: BulkVerb;
  type: ActionType;
  evidence_classes: EvidenceClass[];
  decision?: Verdict;
  facet?: string;
  has_conflict?: boolean;
  needs_revalidation?: boolean;
  approval_ended?: boolean;
  waiting?: boolean;
  stage?: ProposalStage;
}

export interface CodeCount {
  code: string;
  message: string;
  count: number;
}

export interface DecisionPreview {
  id: string;
  verb: BulkVerb;
  type: ActionType;
  evidence_classes: EvidenceClass[];
  expires_at: string;
  matched: number;
  eligible: number;
  files_affected: number;
  groups_affected: number;
  exceptions: CodeCount[];
  notices: CodeCount[];
}

export type PreviewView = 'items' | 'groups' | 'files';
export type PreviewSection = 'eligible' | 'exceptions' | 'skipped';

export interface StoredPreview extends DecisionPreview {
  state: 'open' | 'expired' | 'confirmed';
  result: BulkResult | null;
}

export interface PreviewItem {
  action_id: string;
  target_path: string;
  counterpart_path: string;
  changes: ProposalChange[];
  code: string | null;
  message: string | null;
}

/** One list, keyed by the view asked for. */
export interface PreviewPage {
  total: number;
  page: number;
  pages: number;
  items?: PreviewItem[];
  groups?: { group_keys: string[]; paths: string[]; count: number }[];
  files?: { path: string; count: number }[];
}

export interface BulkResult {
  applied: number;
  skipped: number;
  skips: CodeCount[];
  confirmed_at: string;
  /** Members the owner left out of a metadata preview. */
  left_out?: number;
  /** Null when the result is re-read rather than returned by the confirm. */
  dependents_flagged?: number | null;
}

export const TERMINAL_JOB_STATES = ['succeeded', 'failed', 'cancelled'] as const;

export function isTerminal(state: string): boolean {
  return (TERMINAL_JOB_STATES as readonly string[]).includes(state);
}

/**
 * Whether a failed write is known to have changed nothing. A 4xx is a refusal;
 * a lost connection or a 5xx may come after the server has committed.
 */
export function wasRefused(error: unknown): boolean {
  return error instanceof ApiError && error.status >= 400 && error.status < 500;
}

/** A naming template as the server stores and accepts it (ADR-0049). */
export interface PathTemplate {
  schema: 1;
  mode: 'template';
  engine: 1;
  folder: { preset: string; pattern: string };
  filename: { preset: string; pattern: string };
  track_digits: number;
  replacement: string;
  articles: string[];
  article_style: 'keep' | 'move_to_end';
  max_name_bytes: number;
  fallbacks: { artist: string; album: string; year: string; genre: string };
}

export interface NamingPreset {
  key: string;
  label: string;
  pattern: string;
}

export interface SavedNaming {
  version: number;
  /** Null when the owner has never saved one; `template` is then the default. */
  saved_at: string | null;
  template: PathTemplate;
  folder_presets: NamingPreset[];
  filename_presets: NamingPreset[];
  fields: { name: string; label: string; needs_brackets: boolean }[];
  reserved_places: string[];
}

export interface TemplateProblem {
  where: string;
  code: string;
  message: string;
  position: number | null;
}

export type PathStatus = 'moves' | 'unchanged' | 'clash' | 'no_title' | 'reserved';

export interface PathNotes {
  fallbacks: string[];
  left_out: string[];
  shortened: boolean;
}

export interface TemplateCheck {
  valid: boolean;
  problems: TemplateProblem[];
  examples: {
    tags: Record<string, string | null>;
    current_path: string;
    projected_path: string | null;
    status: PathStatus;
    notes: PathNotes;
  }[];
}

export interface PathPreview {
  id: string;
  created_at: string;
  template: PathTemplate;
  saved_version: number | null;
  counts: Record<PathStatus | 'tracks', number>;
  clash_groups: number;
  other_files_staying: number;
  used: {
    state: 'approved';
    files_with_approved_changes: number;
    set_aside: number;
    approvals_not_counted: number;
  };
  changed_since: { code: string; message: string }[];
}

export interface PreviewFile {
  file_id: string;
  current_path: string;
  projected_path: string | null;
  status: PathStatus;
  notes: PathNotes;
}

export interface PathClash {
  position: number;
  kind: 'same_destination' | 'occupied' | 'folder_spelling' | 'file_and_folder' | 'swap';
  differs_by: 'nothing' | 'case' | 'unicode';
  place: string;
  message: string;
  member_count: number;
  members: { file_id: string; current_path: string; projected_path: string | null; moves: boolean }[];
}

/** What planning the matched files of a preview would do. Reading it writes nothing. */
export interface MovePlanCheck {
  preview_id: string;
  search: string;
  matched: number;
  moves: number;
  already_planned: number;
  will_end: number;
  approvals_ending: number;
  left: {
    total: number;
    reasons: CodeCount[];
    /** The first 50 of them. */
    files: {
      file_id: string;
      current_path: string;
      projected_path: string | null;
      code: string;
      message: string;
      in_the_way: string | null;
    }[];
  };
  /** Why planning would be refused as things stand. */
  problems: { code: string; message: string }[];
}

export interface ConflictFile {
  file_id: string;
  path: string;
}

/** A review group a refused decision would have left with no copy to keep. */
export interface DecisionConflict {
  group_key: string;
  reason: string;
  members?: number;
  files?: ConflictFile[];
  /** The copy to keep. Null when none of them is playable. */
  keep?: ConflictFile | null;
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly correlationId?: string,
    /** Groups a refused decision would have left with no copy to keep. */
    readonly conflicts?: DecisionConflict[],
    /** A refused batch request: which rule refused it, and what had changed. */
    readonly batch?: { code?: string; changes?: BatchChanges },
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
  changes?: BatchChanges;
  detail?: string | { msg?: string }[];
  /** Structured refusal detail. Release 0.3's decision refusals name the
   * review groups they would empty, and the interface has to show them. */
  details?: {
    conflicts?: DecisionConflict[];
    /** Why the audio endpoint refused (ADR-0024), e.g. `file_missing`. */
    reason?: string;
  } | null;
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
    let conflicts: DecisionConflict[] | undefined;
    let batch: ApiError['batch'];
    try {
      const body = (await response.json()) as ErrorBody;
      if (body.message) message = body.message;
      else if (typeof body.detail === 'string') message = body.detail;
      else if (Array.isArray(body.detail) && body.detail[0]?.msg) message = body.detail[0].msg;
      correlationId = body.correlation_id;
      conflicts = body.details?.conflicts;
      batch = { code: body.code, changes: body.changes };
    } catch {
      // A non-JSON body (a proxy error page) is still an error; the status above is the useful part.
    }
    throw new ApiError(message, response.status, correlationId, conflicts, batch);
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
  audioSummary: () => request<AudioSummary>('/audio/summary'),
  audioTracks: (filter: {
    state: MeasureState | '';
    search: string;
    page: number;
    page_size: number;
  }) => request<AudioTrackPage>(`/audio/tracks${query(filter)}`),
  measureAudio: (body: { what: MeasureWhat; retry_failed?: boolean }) =>
    request<{ job_id: string }>('/audio/measurements', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  metadataSummary: () => request<MetadataSummary>('/metadata/summary'),
  setMetadataProvider: (key: string, enabled: boolean) =>
    request<MetadataProvider>(`/metadata/providers/${key}`, {
      method: 'PUT',
      body: JSON.stringify({ enabled }),
    }),
  previewLookup: (lookup: LookupRequest) =>
    request<LookupPreview>('/metadata/lookups/preview', {
      method: 'POST',
      body: JSON.stringify(lookup),
    }),
  startLookup: (lookup: LookupRequest) =>
    request<{ job_id: string; state: string; files: number }>('/metadata/lookups', {
      method: 'POST',
      body: JSON.stringify(lookup),
    }),
  reviewSummary: () => request<ReviewSummary>('/metadata/review/summary'),
  reviewFiles: (filter: ReviewFilter & { page: number; page_size: number }) =>
    request<ReviewFilePage>(`/metadata/review/files${query({ ...filter })}`),
  reviewRecordings: (filter: { search: string; page: number }) =>
    request<ReviewRecordingPage>(`/metadata/review/recordings${query(filter)}`),
  searchByHand: (fileId: string, search: SearchByHand) =>
    request<MetadataDetail>(`/metadata/files/${fileId}/searches`, {
      method: 'POST',
      body: JSON.stringify(search),
    }),
  rules: () => request<Rules>('/metadata/rules'),
  previewRule: (draft: RuleDraft & { rule_key?: string }) =>
    request<RulePreview>('/metadata/rules/preview', {
      method: 'POST',
      body: JSON.stringify(draft),
    }),
  saveRule: (
    ruleKey: string | undefined,
    rule: RuleDraft & { name: string; digest: string },
  ) =>
    request<Rule>(ruleKey ? `/metadata/rules/${ruleKey}` : '/metadata/rules', {
      method: ruleKey ? 'PUT' : 'POST',
      body: JSON.stringify(rule),
    }),
  previewRevoke: (ruleKey: string) =>
    request<RevokePreview>(`/metadata/rules/${ruleKey}/revoke-preview`),
  revokeRule: (ruleKey: string, digest: string) =>
    request<Rules>(`/metadata/rules/${ruleKey}/revoke`, {
      method: 'POST',
      body: JSON.stringify({ digest }),
    }),
  metadataFile: (id: string) => request<MetadataDetail>(`/metadata/files/${id}`),
  answerMetadata: (fileId: string, revisionId: string | null, answer: MetadataAnswer) =>
    request<MetadataDetail>(`/metadata/files/${fileId}/answers`, {
      method: 'POST',
      body: JSON.stringify({ ...answer, revision_id: revisionId }),
    }),
  undoAnswer: (fileId: string, answerId: string) =>
    request<MetadataDetail>(`/metadata/files/${fileId}/answers/${answerId}/undo`, { method: 'POST' }),
  confirmAnswerAgain: (fileId: string, answerId: string, revisionId: string | null) =>
    request<MetadataDetail>(`/metadata/files/${fileId}/answers/${answerId}/still-right`, {
      method: 'POST',
      body: JSON.stringify({ revision_id: revisionId }),
    }),
  problemSummary: () => request<ProblemSummary>('/metadata/problems/summary'),
  problems: (filter: { kind: ProblemKind; view: ProblemView; search: string; page: number }) =>
    request<ProblemPage>(`/metadata/problems${query(filter)}`),
  artistSummary: () => request<ArtistSummary>('/metadata/artists/summary'),
  artists: (filter: { state: ArtistState; search: string; page: number }) =>
    request<ArtistPage>(`/metadata/artists${query(filter)}`),
  artist: (ref: ArtistRef) => request<ArtistDetail>(artistPath(ref)),
  artistTracks: (ref: ArtistRef, filter: { spelling: string; unmatched: boolean; page: number }) =>
    request<ArtistTrackPage>(`${artistPath(ref)}/tracks${query(filter)}`),
  previewArtist: (ref: ArtistRef, choice: ArtistChoice) =>
    request<ArtistPreview>(`${artistPath(ref)}/preview`, {
      method: 'POST',
      body: JSON.stringify(choice),
    }),
  saveArtist: (ref: ArtistRef, choice: ArtistChoice, seen: string) =>
    request<ArtistDetail>(`${artistPath(ref)}/mapping`, {
      method: 'POST',
      body: JSON.stringify({ ...choice, seen }),
    }),
  undoArtist: (ref: ArtistRef, mappingId: string) =>
    request<ArtistDetail>(`${artistPath(ref)}/mapping/${mappingId}/undo`, { method: 'POST' }),
  creditFormat: () => request<CreditFormat>('/metadata/credit-format'),
  saveCreditFormat: (mode: CreditFormat['mode'], expectedVersion: number) =>
    request<CreditFormat>('/metadata/credit-format', {
      method: 'PUT',
      body: JSON.stringify({ mode, expected_version: expectedVersion }),
    }),
  albumSummary: () => request<AlbumSummary>('/metadata/albums/summary'),
  albums: (filter: {
    state: AlbumState;
    search: string;
    page: number;
    page_size: number;
    accepted_by?: string;
  }) =>
    request<AlbumPage>(`/metadata/albums${query(filter)}`),
  coverSummary: () => request<CoverSummary>('/metadata/covers/summary'),
  covers: (filter: { state: CoverState; search: string; page: number; page_size: number }) =>
    request<CoverPage>(`/metadata/covers${query(filter)}`),
  previewAccept: (
    filter: ReviewFilter,
    respell: MatchField[],
    kind: 'match' | 'album' | 'cover' = 'match',
  ) =>
    request<AcceptPreview>('/metadata/accept-previews', {
      method: 'POST',
      body: JSON.stringify(
        kind === 'match'
          ? { ...filter, search: filter.search || undefined, respell }
          : { kind, search: filter.search || undefined, accepted_by: filter.accepted_by },
      ),
    }),
  acceptPreviewSample: (id: string, page: number) =>
    request<AcceptPreviewPage>(`/metadata/accept-previews/${id}/sample${query({ page })}`),
  leaveOut: (id: string, fileIds: string[], leftOut: boolean) =>
    request<LeftOut>(`/metadata/accept-previews/${id}/leave-out`, {
      method: 'POST',
      body: JSON.stringify({ file_ids: fileIds, left_out: leftOut }),
    }),
  acceptPreviewItems: (id: string, page: number) =>
    request<AcceptPreviewPage>(`/metadata/accept-previews/${id}/items${query({ page })}`),
  albumPreviewItems: (id: string, page: number) =>
    request<AlbumPreviewPage>(`/metadata/accept-previews/${id}/items${query({ page })}`),
  coverPreviewItems: (id: string, page: number) =>
    request<CoverPreviewPage>(`/metadata/accept-previews/${id}/items${query({ page })}`),
  confirmAccept: (id: string, expectedCount: number) =>
    request<BulkResult>(`/metadata/accept-previews/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ expected_count: expectedCount }),
    }),

  namingTemplate: () => request<SavedNaming>('/naming/template'),
  checkTemplate: (template: PathTemplate) =>
    request<TemplateCheck>('/naming/check', { method: 'POST', body: JSON.stringify({ template }) }),
  saveTemplate: (template: PathTemplate, expectedVersion: number) =>
    request<SavedNaming>('/naming/template', {
      method: 'PUT',
      body: JSON.stringify({ template, expected_version: expectedVersion }),
    }),
  createPreview: (template: PathTemplate) =>
    request<PathPreview>('/naming/previews', { method: 'POST', body: JSON.stringify({ template }) }),
  latestPreview: () => request<PathPreview | null>('/naming/previews/latest'),
  previewFiles: (
    id: string,
    filter: { status: string; planned?: 'no'; search: string; page: number; page_size: number },
  ) =>
    request<{ files: PreviewFile[]; total: number; page: number; pages: number }>(
      `/naming/previews/${id}/files${query(filter)}`,
    ),
  previewClashes: (id: string, filter: { page: number; page_size: number }) =>
    request<{ clashes: PathClash[]; total: number; page: number; pages: number }>(
      `/naming/previews/${id}/clashes${query(filter)}`,
    ),

  movePlanCheck: (id: string, search: string) =>
    request<MovePlanCheck>(`/naming/previews/${id}/plan${query({ search })}`),
  planMoves: (id: string, body: { search: string; expected_count: number; expected_left: number }) =>
    request<{ job_id: string; state: string }>(`/naming/previews/${id}/plan`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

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
  workspace: () => request<Workspace>('/workspace'),
  skipStage: (stage: string, skipped: boolean) =>
    request<{ stage: string; skipped: boolean; changed_at: string }>(
      `/workspace/stages/${stage}/skip`,
      { method: 'PUT', body: JSON.stringify({ skipped }) },
    ),
  files: (filter: CatalogueFilter) => request<FilePage>(`/catalogue/files${query(filter)}`),
  browse: (by: string, params: { search?: string; page?: number; page_size?: number }) =>
    request<BrowsePage>(`/catalogue/browse${query({ by, ...params })}`),
  distribution: () => request<Distribution>('/catalogue/distribution'),
  file: (id: string) => request<FileDetail>(`/catalogue/files/${id}`),
  fileProjection: (id: string) => request<FileProjection>(`/catalogue/files/${id}/projection`),
  libraryProjection: () => request<LibraryProjection>('/catalogue/projection'),
  selection: (
    filter: Pick<
      CatalogueFilter,
      'search' | 'state' | 'issue' | 'artist' | 'album' | 'format' | 'codec' | 'quality' | 'view'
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

  jobActivity: (query: string) => request<{total: number; jobs: JobActivity[]}>(`/job-activity?${query}`),
  jobs: () => request<{ jobs: Job[] }>('/jobs'),
  job: (id: string) =>
    request<Job & { events: { event: string; at: string; detail?: Record<string, unknown> | null }[] }>(
      `/jobs/${id}`,
    ),
  cancelJob: (id: string) =>
    request<{ job_id: string; state: string }>(`/jobs/${id}/cancel`, { method: 'POST' }),
  retryJob: (id: string) =>
    request<{ job_id: string; retry_of: string; state: string }>(`/jobs/${id}/retry`, {
      method: 'POST',
    }),

  // -- simulation and proposal review (0.4, 0.4.1) --------------------------

  startSimulation: () =>
    request<{ job_id: string; state: string }>('/simulations', { method: 'POST' }),
  latestSimulation: () =>
    request<{ simulations: SimulationRun[] }>('/simulations?page_size=1'),
  proposalSummary: () => request<ProposalSummary>('/actions/summary'),
  proposals: (filter: ProposalFilter) =>
    request<{ actions: Proposal[]; total: number; page: number; pages: number }>(
      `/actions${query(filter)}`,
    ),
  proposalGroups: (groupBy: ProposalGroupBy, filter: ProposalFilter) =>
    request<{ group_by: string; groups: ProposalGroup[] }>(
      `/actions/groups${query({ group_by: groupBy, ...filter })}`,
    ),
  proposal: (id: string) => request<ProposalDetail>(`/actions/${id}`),
  decideProposal: (id: string, verdict: Verdict, rejectCompeting?: string[]) =>
    request<{ id: string; verdict: Verdict; rejected_competing: string[] }>(
      `/actions/${id}/decision`,
      { method: 'POST', body: JSON.stringify({ verdict, reject_competing: rejectCompeting }) },
    ),
  revokeProposalDecision: (id: string) =>
    request<ProposalDecision & { dependents_flagged?: { count: number; action_ids: string[] } }>(
      `/actions/${id}/decision/revoke`,
      { method: 'POST' },
    ),
  previewDecisions: (selection: BulkSelection) =>
    request<DecisionPreview>('/actions/decisions/previews', {
      method: 'POST',
      body: JSON.stringify(selection),
    }),
  decisionPreview: (id: string) => request<StoredPreview>(`/actions/decisions/previews/${id}`),
  previewItems: (id: string, view: PreviewView, section: PreviewSection, page: number) =>
    request<PreviewPage>(
      `/actions/decisions/previews/${id}/items${query({ view, section, page, page_size: 25 })}`,
    ),
  confirmDecisions: (id: string, expectedCount: number) =>
    request<BulkResult>(`/actions/decisions/previews/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ expected_count: expectedCount }),
    }),

  // -- execution batch (0.4.3) ----------------------------------------------

  batchReadiness: () => request<BatchReadiness>('/batches/readiness'),
  assembleBatch: () => request<Batch>('/batches', { method: 'POST' }),
  batchOperations: (id: string, type: ActionType | '', page: number) =>
    request<BatchOperationPage>(
      `/batches/${id}/operations${query({ view: 'operations', type, page, page_size: 50 })}`,
    ),
  batchFiles: (id: string, page: number) =>
    request<BatchFilePage>(
      `/batches/${id}/operations${query({ view: 'files', page, page_size: 50 })}`,
    ),
  batchChanges: (id: string, page: number) =>
    request<BatchChanges>(`/batches/${id}/changes${query({ page, page_size: 25 })}`),
  confirmBatch: (id: string, manifestHash: string) =>
    request<Batch>(`/batches/${id}/confirm`, {
      method: 'POST',
      body: JSON.stringify({ manifest_hash: manifestHash }),
    }),
  discardBatch: (id: string) => request<Batch>(`/batches/${id}/discard`, { method: 'POST' }),
  withdrawBatch: (id: string) => request<Batch>(`/batches/${id}/withdraw`, { method: 'POST' }),

  // -- duplicate discovery and review (0.3) ---------------------------------

  analysisStatus: () => request<AnalysisStatus>('/analysis/status'),
  analysisRuns: () => request<{ runs: AnalysisRunSummary[] }>('/analysis/runs'),
  startAnalysis: (mode: 'incremental' | 'full', mechanisms: string[] = []) =>
    request<{ job_id: string; mode: string; mechanisms: string[] }>('/analysis/runs', {
      method: 'POST',
      body: JSON.stringify({ mode, mechanisms }),
    }),

  duplicateSummary: () => request<DuplicateSummary>('/duplicates/summary'),
  duplicateGroups: (filter: GroupFilter) =>
    request<GroupPage>(`/duplicates/groups${query(filter)}`),
  /** The key carries colons and a hash, so it travels as a query parameter. */
  duplicateGroup: (key: string) =>
    request<GroupDetail>(`/duplicates/group?key=${encodeURIComponent(key)}`),
  duplicatePairs: (filter: Record<string, string | number | undefined>) =>
    request<PairPage>(`/duplicates/pairs${query(filter)}`),

  recordGroupDecisions: (
    groupKey: string,
    decisions: { file_id: string; disposition: Disposition }[],
    rationale?: string,
  ) =>
    request<{ group_key: string; recorded: number }>('/duplicates/group/decisions', {
      method: 'POST',
      body: JSON.stringify({ group_key: groupKey, decisions, rationale }),
    }),
  revokeDecision: (id: string) =>
    request<{ revoked: boolean }>(`/duplicates/decisions/${id}/revoke`, { method: 'POST' }),
  decidePair: (id: string, verdict: 'distinct' | 'equivalent', rationale?: string) =>
    request<{ verdict: string; review_group_key: string; recommendation: KeeperSummary | null }>(
      `/duplicates/pairs/${id}/decision`,
      { method: 'POST', body: JSON.stringify({ verdict, rationale }) },
    ),

  /** Freezes the filter into explicit keys, so a bulk action acts on *those*. */
  recordingRules: () => request<RecordingRules>('/duplicates/recording-rules'),
  previewRules: (rules: RecordingRules) =>
    request<RulePreview>('/duplicates/recording-rules/preview', {
      method: 'POST',
      body: JSON.stringify(rules),
    }),
  saveRules: (rules: RecordingRules) =>
    request<{ job_id: string }>('/duplicates/recording-rules', {
      method: 'PUT',
      body: JSON.stringify(rules),
    }),
  verifyCandidates: () =>
    request<{ job_id: string }>('/duplicates/recording-rules/verify', { method: 'POST' }),
  duplicateSelection: (filter: Omit<GroupFilter, 'sort' | 'direction' | 'page' | 'page_size'>) =>
    request<{ count: number; truncated: boolean; group_keys: string[] }>(
      '/duplicates/selection',
      { method: 'POST', body: JSON.stringify(filter) },
    ),
  keeperPreview: (relation: string) =>
    request<BulkPreview & { batch_id: string }>('/duplicates/keeper-batches', {
      method: 'POST',
      body: JSON.stringify({ relation: relation || null }),
    }),
  confirmKeepers: (id: string) =>
    request<{ job_id: string }>(`/duplicates/keeper-batches/${id}`, { method: 'POST' }),
  keeperStatus: (id: string, page = 1) =>
    request<{
      job_id: string | null;
      state: string;
      total: number;
      processed: number;
      saved: number;
      error: string | null;
      skips: { group_key: string; reason: string }[];
    }>(`/duplicates/keeper-batches/${id}?page=${page}`),
  bulkAcceptKeepers: (groupKeys: string[], dryRun: boolean, expectedCount?: number) =>
    request<BulkPreview>('/duplicates/bulk/accept-keepers', {
      method: 'POST',
      body: JSON.stringify({ group_keys: groupKeys, dry_run: dryRun, expected_count: expectedCount }),
    }),

  decideInheritance: (id: string, intent: 'accepted' | 'declined' | 'proposed') =>
    request<{ intent: string; note: string }>(`/duplicates/inheritance/${id}`, {
      method: 'POST',
      body: JSON.stringify({ intent }),
    }),

  takeBackDeclined: (ids: string[]) =>
    request<{ revoked: number }>('/duplicates/declined/revoke', {
      method: 'POST',
      body: JSON.stringify({ ids }),
    }),

  artworkUrl: (sha256: string, thumbnail = true) =>
    `${BASE}/catalogue/artwork/${sha256}?thumbnail=${String(thumbnail)}`,

  /** The range-aware audio stream for one catalogue file (ADR-0024). Handed
   * to an audio element, never fetched by `request`: the response is bytes. */
  cachedPeaks: (revisions: string[]) =>
    request<Record<string, import('./playback/envelope').Envelope>>(
      `/catalogue/cached-peaks?${new URLSearchParams(revisions.map((id) => ['revisions', id]))}`,
    ),
  peaks: (id: string, revision?: string, poll = false) =>
    request<import('./playback/envelope').Envelope>(
      `/catalogue/files/${encodeURIComponent(id)}/peaks${query({revision, poll: poll ? 'true' : undefined})}`,
    ),
  audioUrl: (fileId: string, revision?: string) => `${BASE}/catalogue/files/${encodeURIComponent(fileId)}/audio${revision ? "?revision="+encodeURIComponent(revision) : ""}`,

  /**
   * Ask the audio endpoint *why* a stream failed.
   *
   * A media element reports only a numeric code, and the code for "this codec
   * cannot be decoded" is the same one it reports for an HTTP error response.
   * The two have different honest messages, so after an element error the
   * player asks for one byte and reads the structured envelope. Resolves with
   * `{ status: null }` when the request itself could not be made.
   */
  probeAudio: async (fileId: string, revision?: string): Promise<AudioProbe> => {
    let response: Response;
    try {
      response = await fetch(api.audioUrl(fileId, revision), { headers: { range: 'bytes=0-0' } });
    } catch {
      return { status: null, reason: null };
    }
    if (response.ok) {
      // Only the status matters; do not download the rest of a file.
      void response.body?.cancel().catch(() => undefined);
      return { status: response.status, reason: null };
    }
    let reason: string | null = null;
    try {
      const body = (await response.json()) as ErrorBody;
      if (typeof body.details?.reason === 'string') reason = body.details.reason;
    } catch {
      // A non-JSON body is still a refusal; the status is the useful part.
    }
    return { status: response.status, reason };
  },
};

/** What the audio endpoint answered when asked why playback failed. */
export interface AudioProbe {
  /** HTTP status, or null when the request could not be made at all. */
  status: number | null;
  /** `body.details.reason` from the error envelope, when there was one. */
  reason: string | null;
}

export const webVersion = { version: __WEB_VERSION__, buildSha: __WEB_BUILD_SHA__ };

// ---------------------------------------------------------------------------
// Execution batch (release 0.4.3)
// ---------------------------------------------------------------------------

export interface Batch {
  id: string;
  state: 'draft' | 'confirmed' | 'discarded' | 'withdrawn';
  created_at: string;
  confirmed_at: string | null;
  confirmed_by: string | null;
  closed_at: string | null;
  operation_count: number;
  files_affected: number;
  by_type: Partial<Record<ActionType, number>>;
  dependency_count: number;
  manifest_hash: string;
}

export interface BatchReadiness {
  can_assemble: boolean;
  ready: {
    operations: number;
    files_affected: number;
    by_type: Partial<Record<ActionType, number>>;
  };
  left_out: { total: number; reasons: CodeCount[] };
  conflicts: {
    total: number;
    action_ids: string[];
    /** The first 20 only; `total` counts them all. */
    items: ProposalDetail['conflicts'];
  };
  open_batch: Batch | null;
}

export interface BatchOperation {
  position: number;
  action_id: string;
  type: ActionType;
  facet: string;
  target_file_id: string;
  target_path: string;
  counterpart_path: string;
  changes: ProposalChange[];
  runs_after: { position: number; type: ActionType; facet: string; target_path: string }[];
}

export interface BatchOperationPage {
  operations: BatchOperation[];
  total: number;
  page: number;
  pages: number;
}

export interface BatchFilePage {
  files: { file_id: string; path: string; count: number; types: ActionType[] }[];
  total: number;
  page: number;
  pages: number;
}

export interface BatchChanges {
  batch_id: string;
  still_matches: boolean;
  total: number;
  reasons: CodeCount[];
  approved_since: number;
  last_scan_at: string | null;
  items: {
    position: number;
    action_id: string;
    type: ActionType;
    target_path: string;
    code: string;
    message: string;
  }[];
  page: number;
  pages: number;
}
