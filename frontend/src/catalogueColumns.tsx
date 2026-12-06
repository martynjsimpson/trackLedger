import type { ReactNode } from 'react';
import { Badge, Group, Text, Tooltip } from '@mantine/core';
import type { CatalogueFile } from './api';
import { FileControls } from './components/FileControls';

/**
 * The catalogue's column registry.
 *
 * Every column is keyed by the API payload's own field name, and the registry
 * must be exhaustive over the payload (WORK-023, ADR-0027). The criterion
 * "a field the scanner records becomes offerable without a UI change listing
 * it by hand" cannot be met literally: a column needs a label, a width, a
 * formatter, a CAT-04 treatment for an absent value and, where it is per
 * codec, the codec context ADR-0015 requires, and none of that is in the
 * payload. What is enforced instead is that adding a field to `CatalogueFile`
 * fails `tsc` — and so `make verify` — until this file says how to show it.
 *
 * Which columns are *visible* is a user preference (`preferences.ts`) and is
 * deliberately not imported here. Nothing in this file may feed a server
 * request or a query key: the client asks for the same rows whatever it shows.
 */

/**
 * Payload fields that are not columns, each with the reason. A named constant
 * rather than an inline filter, or the exhaustiveness check would mean
 * nothing: this is the only place a field can opt out, and it must say why.
 * `satisfies` keeps every key a real `CatalogueFile` field.
 */
export const EXCLUDED_FROM_COLUMNS = {
  id: 'An opaque identifier the user cannot read or compare. It is the row key and the handle for the detail and playback requests, not a property of the file; Path is what identifies a file to a person.',
  revision_id:
    'Mechanism, not a property of the file: the handle of the revision the other fields were read from.',
  playable:
    'Mechanism, not a property of the file. It is consumed by the Playback column, which is the only thing it decides.',
  parse_error:
    'Unbounded real-world text (ADR-0012) that belongs in the detail drawer. The State and Parse status columns already carry parse_status.',
} as const satisfies Partial<Record<keyof CatalogueFile, string>>;

type ExcludedField = keyof typeof EXCLUDED_FROM_COLUMNS;

/** Columns that show something the payload has no single field for. */
type SyntheticColumnId = 'playback';

export type CatalogueColumnId = Exclude<keyof CatalogueFile, ExcludedField> | SyntheticColumnId;

/** The field groups the file detail panel presents; Playback is the app's own. */
export type ColumnGroup = 'Metadata' | 'Format' | 'Audio, measured from the file' | 'Identity' | 'Controls';

export const COLUMN_GROUPS: readonly ColumnGroup[] = [
  'Metadata',
  'Format',
  'Audio, measured from the file',
  'Identity',
  'Controls',
];

export interface ColumnSpec {
  /** Header text, and the name in the column picker. */
  label: string;
  /** Extra words for the picker where the header is terse. */
  hint?: string;
  group: ColumnGroup;
  width?: number;
  /** The server's sort key, where the backend can sort on this column. */
  sortKey?: string;
  /** The "Sort by" dropdown label where it differs from the header. */
  sortLabel?: string;
  render: (file: CatalogueFile) => ReactNode;
}

/** The one column that is always kept: the only cell that always identifies a
 * row, because it falls back to the path when the title is null. */
export const MINIMUM_COLUMN: CatalogueColumnId = 'title';

// ---------------------------------------------------------------------------
// Formatting. The first block is the catalogue's original formatters, moved
// here unchanged so the default table is byte-for-byte what it was.
// ---------------------------------------------------------------------------

/** Short label for the format column: container, narrowed by codec where the
 * container alone does not say enough. "M4A" tells you nothing about quality. */
function formatLabel(file: CatalogueFile): string {
  if (file.container === null) return '—';
  if (file.container === 'mp4') return file.audio_codec === 'alac' ? 'M4A·ALAC' : 'M4A·AAC';
  return file.container.toUpperCase();
}

function duration(seconds: number | null): string {
  if (seconds === null) return '—';
  const total = Math.round(seconds);
  return `${String(Math.floor(total / 60))}:${String(total % 60).padStart(2, '0')}`;
}

function bitrate(bps: number | null): string {
  return bps === null ? '—' : `${String(Math.round(bps / 1000))}k`;
}

/** Why a bitrate may not mean what it looks like. Shown on hover rather than
 * inline, so the number stays readable and the caveat stays available. */
function bitrateNote(file: CatalogueFile): string | null {
  if (file.bitrate_bps === null) return null;
  if (file.bitrate_source === 'container_header' && file.lossless) {
    return 'Declared by the container. For ALAC this is the decoded PCM rate, not what the file stores.';
  }
  if (file.lossless) return 'Lossless. Not comparable with a lossy bitrate.';
  return null;
}

function size(bytes: number | null): string {
  if (bytes === null) return '—';
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

// ---------------------------------------------------------------------------
// CAT-04: an absent value says which kind of absent it is.
// ---------------------------------------------------------------------------

/**
 * Why a value is missing. In order: the file has no analysed revision at all,
 * the analysis failed, the property does not exist for this kind of file, and
 * only then "the analysis ran and did not record it". A zero or an empty cell
 * would claim a measurement that was never made.
 */
function absence(file: CatalogueFile, applicable = true): { text: string; hint: string } {
  switch (file.parse_status) {
    case null:
      return { text: 'not analysed', hint: 'This file has not been analysed, so nothing was read from it.' };
    case 'malformed':
      return { text: 'malformed', hint: 'The file is damaged; nothing reliable could be read from it.' };
    case 'unreadable':
      return { text: 'unreadable', hint: 'The file could not be read.' };
    case 'unsupported_format':
      return { text: 'unsupported', hint: 'The format is not one this release analyses.' };
    default:
      return applicable
        ? { text: 'unavailable', hint: 'The file was analysed and this was not recorded.' }
        : { text: 'n/a', hint: 'This property does not exist for this kind of file.' };
  }
}

function Absent({ file, applicable, word }: { file: CatalogueFile; applicable?: boolean; word?: string }) {
  const why = absence(file, applicable);
  const text = word !== undefined && why.text === 'unavailable' ? word : why.text;
  return (
    <Tooltip label={why.hint} withArrow>
      <Text size="xs" c="dimmed" fs="italic">
        {text}
      </Text>
    </Tooltip>
  );
}

/** A tag value. Not set on an analysed file is an ordinary "—", as Album has
 * always shown; a file that was not analysed or is broken says so instead. */
function tagCell(file: CatalogueFile, value: string | null): ReactNode {
  if (value !== null) {
    return (
      <Text size="sm" lineClamp={1}>
        {value}
      </Text>
    );
  }
  if (file.parse_status !== 'ok') return <Absent file={file} />;
  return (
    <Text size="sm" c="dimmed">
      —
    </Text>
  );
}

/** A per-codec property carries its codec, so two rows are never compared as
 * though the number meant the same thing (ADR-0015). */
function withCodec(file: CatalogueFile, text: string): ReactNode {
  return (
    <Group gap={4} wrap="nowrap">
      <Text size="sm">{text}</Text>
      {file.audio_codec !== null && (
        <Text size="xs" c="dimmed">
          · {file.audio_codec.toUpperCase()}
        </Text>
      )}
    </Group>
  );
}

function bitrateSourceLabel(source: string): string {
  switch (source) {
    case 'frame_header':
      return 'Frame headers';
    case 'frame_sizes':
      return 'Frame sizes';
    case 'container_header':
      return 'Container header';
    default:
      return source;
  }
}

const KIND_LABELS: Record<string, string> = {
  audio_supported: 'Audio',
  audio_unsupported: 'Audio (unsupported)',
  ancillary: 'Ancillary',
  other: 'Other',
};

function plain(text: string): ReactNode {
  return <Text size="sm">{text}</Text>;
}

function dimmedText(text: string): ReactNode {
  return (
    <Text size="sm" c="dimmed">
      {text}
    </Text>
  );
}

/**
 * Declaration order is the "Sort by" dropdown's order, so the sortable
 * columns come first in the order the dropdown has always had. The picker
 * groups by `group`, not by position.
 */
export const COLUMNS: Record<CatalogueColumnId, ColumnSpec> = {
  path: {
    label: 'Path',
    group: 'Identity',
    sortKey: 'path',
    render: (file) => (
      <Text size="xs" ff="monospace" lineClamp={1}>
        {file.path}
      </Text>
    ),
  },
  artist: {
    label: 'Artist',
    group: 'Metadata',
    sortKey: 'artist',
    render: (file) => (
      <Text size="sm" lineClamp={1}>
        {file.artist ?? <Text span c="dimmed">—</Text>}
      </Text>
    ),
  },
  title: {
    label: 'Title',
    group: 'Metadata',
    sortKey: 'title',
    render: (file) => (
      <Text size="sm" lineClamp={1}>
        {file.title ?? <Text span c="dimmed" ff="monospace" fz="xs">{file.path}</Text>}
      </Text>
    ),
  },
  album: {
    label: 'Album',
    group: 'Metadata',
    sortKey: 'album',
    render: (file) => (
      <Text size="sm" lineClamp={1} c={file.album ? undefined : 'dimmed'}>
        {file.album ?? '—'}
      </Text>
    ),
  },
  size_bytes: {
    label: 'Size',
    group: 'Audio, measured from the file',
    width: 90,
    sortKey: 'size',
    render: (file) => (
      <Text size="sm" c="dimmed">
        {size(file.size_bytes)}
      </Text>
    ),
  },
  duration_seconds: {
    label: 'Time',
    hint: 'Duration',
    group: 'Audio, measured from the file',
    width: 70,
    sortKey: 'duration',
    sortLabel: 'Duration',
    render: (file) => (
      <Text size="sm" c="dimmed">
        {duration(file.duration_seconds)}
      </Text>
    ),
  },
  bitrate_bps: {
    label: 'Rate',
    hint: 'Bitrate. Not comparable across codecs.',
    group: 'Audio, measured from the file',
    width: 70,
    sortKey: 'bitrate',
    sortLabel: 'Bitrate',
    render: (file) => {
      const note = bitrateNote(file);
      return note ? (
        <Tooltip label={note} multiline w={260} withArrow>
          <Text size="sm" c="dimmed" style={{ textDecoration: 'underline dotted' }}>
            {bitrate(file.bitrate_bps)}
          </Text>
        </Tooltip>
      ) : (
        <Text size="sm" c="dimmed">
          {bitrate(file.bitrate_bps)}
        </Text>
      );
    },
  },
  genre: {
    label: 'Genre',
    group: 'Metadata',
    render: (file) => tagCell(file, file.genre),
  },
  year: {
    label: 'Year',
    group: 'Metadata',
    width: 70,
    render: (file) => tagCell(file, file.year),
  },
  track_number: {
    label: 'Track',
    group: 'Metadata',
    width: 70,
    render: (file) => tagCell(file, file.track_number),
  },
  bpm: {
    label: 'BPM (from tag)',
    hint: 'Read from the tag, not measured from the audio',
    group: 'Metadata',
    width: 100,
    render: (file) => tagCell(file, file.bpm),
  },
  musical_key: {
    label: 'Key (from tag)',
    hint: 'Read from the tag, not measured from the audio',
    group: 'Metadata',
    width: 100,
    render: (file) => tagCell(file, file.musical_key),
  },
  has_tags: {
    label: 'Tags',
    hint: 'Whether the file carries any tags at all',
    group: 'Metadata',
    width: 90,
    render: (file) =>
      file.parse_status !== 'ok' ? (
        <Absent file={file} />
      ) : file.has_tags ? (
        plain('Yes')
      ) : (
        <Text size="sm" c="orange">
          No tags
        </Text>
      ),
  },
  container: {
    label: 'Format',
    hint: 'Container, narrowed by codec for M4A',
    group: 'Format',
    width: 95,
    render: (file) => (
      <Group gap={4} wrap="nowrap">
        <Text size="xs" ff="monospace" c={file.container ? undefined : 'dimmed'}>
          {formatLabel(file)}
        </Text>
        {file.lossless === true && file.container !== 'flac' && (
          <Badge color="violet" variant="light" size="xs">
            lossless
          </Badge>
        )}
      </Group>
    ),
  },
  audio_codec: {
    label: 'Codec',
    group: 'Format',
    width: 90,
    render: (file) =>
      file.audio_codec !== null ? (
        <Text size="xs" ff="monospace">
          {file.audio_codec.toUpperCase()}
        </Text>
      ) : (
        <Absent file={file} />
      ),
  },
  codec: {
    label: 'Codec detail',
    hint: 'The detailed descriptor as read, e.g. mp3-mpeg1-layer3',
    group: 'Format',
    width: 150,
    render: (file) =>
      file.codec !== null ? (
        <Text size="xs" ff="monospace" lineClamp={1}>
          {file.codec}
        </Text>
      ) : (
        <Absent file={file} />
      ),
  },
  lossless: {
    label: 'Compression',
    hint: 'Describes the codec, not where the audio came from',
    group: 'Format',
    width: 110,
    render: (file) =>
      file.lossless === null ? (
        <Absent file={file} word="unknown" />
      ) : file.lossless ? (
        <Badge color="violet" variant="light" size="sm">
          Lossless
        </Badge>
      ) : (
        plain('Lossy')
      ),
  },
  bit_depth: {
    label: 'Bit depth',
    hint: 'Lossless codecs only',
    group: 'Format',
    width: 110,
    render: (file) =>
      file.bit_depth !== null ? (
        withCodec(file, `${String(file.bit_depth)}-bit`)
      ) : (
        <Absent file={file} applicable={file.lossless !== false} />
      ),
  },
  kind: {
    label: 'File kind',
    hint: 'Classification by extension',
    group: 'Format',
    width: 130,
    render: (file) => dimmedText(KIND_LABELS[file.kind] ?? file.kind),
  },
  bitrate_mode: {
    label: 'Bitrate mode',
    hint: 'Per codec. Not comparable across codecs.',
    group: 'Audio, measured from the file',
    width: 130,
    render: (file) =>
      file.bitrate_mode !== null ? (
        withCodec(file, file.bitrate_mode.toUpperCase())
      ) : (
        <Absent file={file} />
      ),
  },
  bitrate_source: {
    label: 'Bitrate source',
    hint: 'How the bitrate was obtained. Not comparable across codecs.',
    group: 'Audio, measured from the file',
    width: 160,
    render: (file) =>
      file.bitrate_source !== null ? (
        withCodec(file, bitrateSourceLabel(file.bitrate_source))
      ) : (
        <Absent file={file} />
      ),
  },
  sample_rate_hz: {
    label: 'Sample rate',
    group: 'Audio, measured from the file',
    width: 110,
    render: (file) =>
      file.sample_rate_hz !== null ? dimmedText(`${String(file.sample_rate_hz)} Hz`) : <Absent file={file} />,
  },
  channels: {
    label: 'Channels',
    group: 'Audio, measured from the file',
    width: 90,
    render: (file) =>
      file.channels !== null ? dimmedText(String(file.channels)) : <Absent file={file} />,
  },
  sha256: {
    label: 'SHA-256',
    hint: 'Shown shortened; hover for the whole digest',
    group: 'Identity',
    width: 130,
    render: (file) =>
      file.sha256 !== null ? (
        <Text size="xs" ff="monospace" title={file.sha256}>
          {file.sha256.slice(0, 12)}…
        </Text>
      ) : (
        <Absent file={file} />
      ),
  },
  state: {
    label: 'State',
    group: 'Identity',
    width: 110,
    render: (file) => {
      const broken = file.parse_status !== null && file.parse_status !== 'ok';
      return broken ? (
        <Badge color="red" variant="light" size="sm">
          {file.parse_status}
        </Badge>
      ) : file.state !== 'present' ? (
        <Badge color="gray" variant="light" size="sm">
          {file.state}
        </Badge>
      ) : (
        <Badge color="teal" variant="light" size="sm">
          ok
        </Badge>
      );
    },
  },
  parse_status: {
    label: 'Parse status',
    hint: 'The analysis outcome on its own',
    group: 'Identity',
    width: 130,
    render: (file) =>
      file.parse_status === null ? (
        <Absent file={file} />
      ) : (
        <Badge color={file.parse_status === 'ok' ? 'teal' : 'red'} variant="light" size="sm">
          {file.parse_status}
        </Badge>
      ),
  },
  playback: {
    label: 'Playback',
    group: 'Controls',
    width: 90,
    render: (file) => <FileControls file={file} />,
  },
};

export function isCatalogueColumnId(value: unknown): value is CatalogueColumnId {
  return typeof value === 'string' && Object.hasOwn(COLUMNS, value);
}

/** Every column the registry offers, in declaration order. */
export const ALL_COLUMN_IDS = Object.keys(COLUMNS).filter(isCatalogueColumnId);

/**
 * The "Sort by" options: the full registry filtered by "has a server sort
 * key", never the visible columns, so hiding a column cannot narrow a sort.
 * "First seen" has no column (the list payload does not carry it) and is
 * dropdown-only.
 */
export const SORT_OPTIONS: readonly { value: string; label: string }[] = [
  ...ALL_COLUMN_IDS.flatMap((id) => {
    const spec = COLUMNS[id];
    return spec.sortKey === undefined ? [] : [{ value: spec.sortKey, label: spec.sortLabel ?? spec.label }];
  }),
  { value: 'added', label: 'First seen' },
];

// ---------------------------------------------------------------------------
// Pure edits of the chosen list. The stored value is the user's positive,
// ordered list of ids, so each of these returns a new list and none can
// produce an empty one: the minimum column is never removable.
// ---------------------------------------------------------------------------

export function addColumn(
  columns: readonly CatalogueColumnId[],
  id: CatalogueColumnId,
): readonly CatalogueColumnId[] {
  return columns.includes(id) ? columns : [...columns, id];
}

export function removeColumn(
  columns: readonly CatalogueColumnId[],
  id: CatalogueColumnId,
): readonly CatalogueColumnId[] {
  return id === MINIMUM_COLUMN ? columns : columns.filter((existing) => existing !== id);
}

/** Moves one place earlier (-1) or later (1). A move off either end is a no-op. */
export function moveColumn(
  columns: readonly CatalogueColumnId[],
  id: CatalogueColumnId,
  delta: -1 | 1,
): readonly CatalogueColumnId[] {
  const from = columns.indexOf(id);
  const to = from + delta;
  if (from === -1 || to < 0 || to >= columns.length) return columns;
  const next = [...columns];
  const moved = next.splice(from, 1);
  next.splice(to, 0, ...moved);
  return next;
}
