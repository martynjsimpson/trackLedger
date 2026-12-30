import { Badge, type MantineColor } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import {
  api, type Agreement, type AlbumState, type CoverState, type MetadataFile, type MetadataState,
  type PairSide, type Release, type ReviewGroup, type Strength,
} from '../api';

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

/** In the order the Matches tab shows them. */
export const GROUP_LABEL: Record<ReviewGroup, string> = {
  strong: 'Strong matches',
  check_artist: 'Check the artist',
  ambiguous: 'Ambiguous',
  unmatched: 'Unmatched',
  needs_another_look: 'Needs another look',
  changes_to_approve: 'Changes to approve',
  settled: 'Settled',
  none_right: 'None right',
  not_looked_up: 'Not looked up yet',
};

export const STRENGTH_LABEL: Record<Strength, string> = {
  named: 'Found by a code in the file',
  agrees: 'Artist, title, version and length all agree',
  partly: 'The artist agrees only in part',
};

/** Queries that move whenever an answer, a lookup or a rule does. */
export const REVIEW_KEYS = [
  'metadata-review-summary', 'metadata-review-files', 'metadata-review-recordings',
  'metadata-rules', 'album-summary', 'albums', 'cover-summary', 'covers',
];

/** In the order the Albums tab shows them. */
export const ALBUM_STATE_LABEL: Record<AlbumState, string> = {
  to_find: 'To find',
  clear: 'Clear',
  review: 'To review',
  unresolved: 'Not found',
  copy_offers: 'A copy offers one',
  chosen: 'Chosen',
  left_blank: 'Left blank',
  has_album: 'Has an album',
  needs_another_look: 'Needs another look',
  out_of_date: 'Out of date',
};

/** In the order the Covers tab shows them. */
export const COVER_STATE_LABEL: Record<CoverState, string> = {
  to_find: 'To find',
  ready: 'Ready to add',
  not_found: 'Not found',
  failed: 'Could not be fetched',
  copy_offers: 'A copy offers one',
  has_cover: 'Has a cover',
  answered: 'Answered',
  needs_another_look: 'Needs another look',
};

export const NO_RELEASE_WORDS =
  'Choose this track\'s album first. A cover is only looked for once the release is settled.';

export function releaseName(release: Release): string {
  const year = release.offer.year.value;
  return year ? `${release.title} (${year})` : release.title;
}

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
export const aboutTime = (seconds: number) => `about ${duration(seconds)}`;

export function duration(seconds: number): string {
  const said = (count: number, unit: string) => `${count} ${unit}${count === 1 ? '' : 's'}`;
  if (seconds < 60) return `${said(Math.max(1, Math.ceil(seconds)), 'second')}`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${said(minutes, 'minute')}`;
  const rest = minutes % 60;
  return `${said(Math.floor(minutes / 60), 'hour')}${rest ? ` ${said(rest, 'minute')}` : ''}`;
}

export function useMetadataSummary() {
  return useQuery({
    queryKey: ['metadata-summary'],
    queryFn: api.metadataSummary,
    refetchInterval: (query) => (query.state.data?.lookup ? 1500 : false),
  });
}
