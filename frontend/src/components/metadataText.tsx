import { Badge, type MantineColor } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, type Agreement, type MetadataFile, type MetadataState, type PairSide } from '../api';

/** Words and formatting shared by everything that shows a lookup result. */

export const STATE_LABEL: Record<MetadataState, string> = {
  matched: 'Matched',
  ambiguous: 'Ambiguous',
  unmatched: 'Unmatched',
  accepted: 'Accepted',
  none_right: 'None right',
  needs_another_look: 'Needs another look',
  out_of_date: 'Out of date',
  not_looked_up: 'Not looked up',
};

const REASONS: Record<string, string> = {
  one_match: 'One recording agrees on artist, title, version and duration',
  several_matches: 'More than one recording fits equally well',
  not_certain: 'Something similar was found, but not everything could be confirmed',
  identifier_conflict: 'The code in the file points to a different recording from the one that fits',
  all_differ: 'Only different versions or recordings were found',
  nothing_found: 'MusicBrainz has nothing that fits',
  missing_tags: 'The file has no artist or title to ask about',
  all_rejected: 'Nothing fits, apart from what you rejected',
};

export const CHANGED_SINCE_ANSWER =
  'The file has changed since you answered. Your answer is not being used.';

/** Once the owner has answered, what the lookup found is no longer the reason. */
const ANSWERED: MetadataState[] = ['accepted', 'none_right', 'needs_another_look'];

export function reasonWords(state: MetadataState, reason: string | null): string {
  if (ANSWERED.includes(state)) return '';
  const words = reason ? (REASONS[reason] ?? reason) : '';
  if (state !== 'out_of_date') return words;
  return `${words}${words ? '. ' : ''}The file or an approved change is newer than this result.`;
}

/** The shape the play control takes. */
export function asPlayable(file: MetadataFile): PairSide {
  return { ...file, path: file.relative_path, bitrate_source: null };
}

export function recordingName(recording: {
  artist: string;
  title: string;
  version: string | null;
}): string {
  const version = recording.version ? ` (${recording.version})` : '';
  return `${recording.artist} - ${recording.title}${version}`;
}

const AGREEMENT: Record<Agreement, { colour: MantineColor; glyph: string; label: string }> = {
  agrees: { colour: 'teal', glyph: '✓', label: 'Agrees' },
  partly: { colour: 'yellow', glyph: '~', label: 'Partly agrees' },
  differs: { colour: 'red', glyph: '✕', label: 'Differs' },
  unknown: { colour: 'gray', glyph: '?', label: 'Not known' },
};

export function AgreementBadge({ value }: { value: Agreement }) {
  const { colour, glyph, label } = AGREEMENT[value];
  return (
    <Badge color={colour} variant="light" radius="sm">
      <span aria-hidden="true">{glyph}</span> {label}
    </Badge>
  );
}

/** How long a lookup is expected to take, roughly. */
export function aboutTime(seconds: number): string {
  const said = (count: number, unit: string) => `${count} ${unit}${count === 1 ? '' : 's'}`;
  if (seconds < 60) return `about ${said(Math.max(1, Math.ceil(seconds)), 'second')}`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `about ${said(minutes, 'minute')}`;
  const rest = minutes % 60;
  return `about ${said(Math.floor(minutes / 60), 'hour')}${rest ? ` ${said(rest, 'minute')}` : ''}`;
}

export function useMetadataSummary() {
  return useQuery({
    queryKey: ['metadata-summary'],
    queryFn: api.metadataSummary,
    refetchInterval: (query) => (query.state.data?.lookup ? 1500 : false),
  });
}
