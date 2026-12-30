import { useState } from 'react';
import {
  Alert, Anchor, Badge, Button, Card, Drawer, Group, List, Loader, SimpleGrid, Stack, Text, Title,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import {
  api, type ArtistRef, type LookupRequest, type MetadataCandidate, type MetadataDetail,
} from '../api';
import { filename, formatClock } from '../playback/describe';
import { AlbumSection } from './AlbumSection';
import { AudioReadings } from './AudioReadings';
import { CoverSection } from './CoverSection';
import { ProblemText } from './ProblemText';
import { FileControls } from './FileControls';
import {
  AcceptForm, type Answering, useAnswering, YourAnswer, YourValues,
} from './MetadataAnswers';
import { LookupDialog } from './LookupDialog';
import { ManualSearch } from './ManualSearch';
import { AgreementBadge, asPlayable, reasonWords, STATE_LABEL, useMetadataSummary } from './metadataText';

/** One track's current values beside what MusicBrainz offered for it. */
export function MetadataTrackDrawer({
  fileId,
  onClose,
  onOpenProposals,
  onOpenArtist,
}: {
  fileId: string | null;
  onClose: () => void;
  onOpenProposals?: (proposalId?: string) => void;
  onOpenArtist?: (artist: ArtistRef) => void;
}) {
  const { data, error } = useQuery({
    queryKey: ['metadata-file', fileId],
    queryFn: () => api.metadataFile(fileId as string),
    enabled: fileId !== null,
    refetchInterval: (query) => (query.state.data?.search?.status === 'waiting' ? 3000 : false),
  });

  return (
    <Drawer opened={fileId !== null} onClose={onClose} position="right" size="xl" title="Track">
      {error && <Alert color="red">{error.message}</Alert>}
      {!data && !error && <Loader />}
      {data && (
        <Track
          key={data.file.file_id}
          data={data}
          onOpenProposals={onOpenProposals}
          onOpenArtist={onOpenArtist}
        />
      )}
    </Drawer>
  );
}

function Track({
  data,
  onOpenProposals,
  onOpenArtist,
}: {
  data: MetadataDetail;
  onOpenProposals?: (proposalId?: string) => void;
  onOpenArtist?: (artist: ArtistRef) => void;
}) {
  const answering = useAnswering(data);
  const summary = useMetadataSummary().data;
  const [lookup, setLookup] = useState<LookupRequest | null>(null);
  const { current, asked, file } = data;
  const askedArtist = asked?.artist ?? current.artist;
  const askedTitle = asked?.title ?? current.title;
  const reason = data.state === 'not_looked_up' ? '' : reasonWords(data.state, data.reason);
  // Out of date, a difference may come from a later scan rather than an approval.
  const usedApprovals =
    data.state !== 'out_of_date' &&
    asked !== null &&
    (askedArtist !== current.artist || askedTitle !== current.title);

  return (
    <Stack gap="md" style={{ overflowWrap: 'anywhere' }}>
      <Group gap="xs" wrap="nowrap" justify="space-between">
        <Title order={4} style={{ flex: 1, minWidth: 0 }}>
          {current.title ?? filename(file.relative_path)}
        </Title>
        <FileControls file={asPlayable(file)} />
      </Group>
      <Text size="xs" c="dimmed" ff="monospace">
        {file.relative_path}
      </Text>
      <Text size="sm">
        <b>{STATE_LABEL[data.state]}</b>
        {reason && `: ${reason}`}
      </Text>
      {data.sound && data.sound !== 'heard' && <Text size="sm">{SOUND_WORDS[data.sound]}</Text>}
      {data.problems.length > 0 && (
        <Card withBorder radius="md" padding="sm" role="group" aria-label="Problems">
          <Stack gap="xs">
            <Title order={5}>Problems</Title>
            {data.problems.map((problem) => (
              <ProblemText
                key={`${problem.field}-${problem.kind}`}
                problem={problem}
                onOpenArtist={onOpenArtist}
              />
            ))}
          </Stack>
        </Card>
      )}
      <YourAnswer
        data={data}
        answering={answering}
        onOpenProposals={onOpenProposals && (() => onOpenProposals())}
      />
      {usedApprovals && (
        <Text size="sm">
          Looked up as {askedArtist} - {askedTitle}, using changes you approved.
        </Text>
      )}
      {data.album && (
        <AlbumSection
          data={data}
          album={data.album}
          answering={answering}
          onFind={
            summary?.provider.enabled
              ? () => setLookup({ scope: 'file', file_id: file.file_id, question: 'album' })
              : undefined
          }
          busy={!!summary?.lookup}
          onOpenProposals={onOpenProposals}
        />
      )}
      {data.cover && (
        <CoverSection
          data={data}
          cover={data.cover}
          onFind={
            summary?.covers.enabled
              ? () => setLookup({ scope: 'file', file_id: file.file_id, question: 'cover' })
              : undefined
          }
          busy={!!summary?.lookup}
          onOpenProposals={onOpenProposals}
        />
      )}
      {summary?.provider.enabled && (
        <Group gap="xs">
          <Button
            variant="light"
            size="xs"
            disabled={summary.lookup !== null}
            onClick={() => setLookup({ scope: 'file', file_id: file.file_id })}
          >
            {data.state === 'not_looked_up' ? 'Look up' : 'Look up again'}
          </Button>
          {summary.lookup && (
            <Text size="sm" c="dimmed">
              A lookup is already running
            </Text>
          )}
        </Group>
      )}

      <SimpleGrid cols={{ base: 1, sm: data.candidates.length ? 2 : 1 }} spacing="md">
        <Card withBorder radius="md" padding="sm" style={{ alignSelf: 'start' }}>
          <Stack gap="xs">
            <Title order={5}>In your file now</Title>
            <Value label="Artist" value={current.artist} />
            <Value label="Title" value={current.title} />
            <Value label="Album" value={current.album} />
            <Value
              label="Duration"
              value={current.duration_seconds === null ? null : formatClock(current.duration_seconds)}
            />
          </Stack>
        </Card>
        {data.candidates.length > 0 && (
          <Stack gap="md">
            {data.candidates.map((candidate) => (
              <Candidate
                key={candidate.recording_id}
                candidate={candidate}
                data={data}
                answering={answering}
              />
            ))}
            {data.answers.match?.recording_id !== null && (
              <Button
                variant="default"
                disabled={answering.busy}
                onClick={() => answering.answer({ answer: 'none' })}
              >
                None of these
              </Button>
            )}
          </Stack>
        )}
      </SimpleGrid>
      <ManualSearch
        data={data}
        offered={summary?.provider.enabled ?? false}
        bySound={!!summary?.sound.configured && summary.sound.enabled}
        result={(candidate, acceptable) => (
          <Candidate
            key={candidate.recording_id}
            acceptable={acceptable}
            soundSearch={data.search?.kind === 'sound'}
            candidate={candidate}
            data={data}
            answering={answering}
          />
        )}
      />
      <AudioReadings data={data} answering={answering} />
      <YourValues data={data} answering={answering} />
      <LookupDialog request={lookup} onClose={() => setLookup(null)} />
    </Stack>
  );
}

function Value({ label, value }: { label: string; value: string | null }) {
  return (
    <div>
      <Text size="xs" c="dimmed">
        {label}
      </Text>
      <Text size="sm" c={value === null ? 'dimmed' : undefined}>
        {value ?? 'not set'}
      </Text>
    </div>
  );
}

const SOURCE: Record<MetadataCandidate['source'], string> = {
  recording_id: 'MusicBrainz ID',
  isrc: 'ISRC',
  search: 'search',
  sound: 'how it sounds',
  manual: 'your search',
};

const SOUND_WORDS: Record<Exclude<NonNullable<MetadataDetail['sound']>, 'heard'>, string> = {
  nothing: 'AcoustID does not know this recording.',
  no_fingerprint: 'Not identified by sound: this track has not been checked for duplicates.',
  refused: 'Not identified by sound: AcoustID refused the key.',
  unavailable: 'Not identified by sound: AcoustID did not answer.',
  unusable: 'Not identified by sound: AcoustID could not use the fingerprint.',
};

const RELEASES_SHOWN = 5;

function Candidate({
  candidate,
  data,
  answering,
  acceptable = true,
  soundSearch = false,
}: {
  candidate: MetadataCandidate;
  data: MetadataDetail;
  answering: Answering;
  acceptable?: boolean;
  /** A result of "Identify by sound", which arrives as `manual` like any search by hand. */
  soundSearch?: boolean;
}) {
  const [choosing, setChoosing] = useState(false);
  const { comparison, rejected } = candidate;
  const accepted = data.answers.match?.recording_id === candidate.recording_id;
  // A rule's acceptance is stopped on one track by answering it, so the buttons stay.
  const open = acceptable && !rejected && (!accepted || data.answers.match?.id === null);
  // A search result is only accepted or left; it is not one of the track's own matches.
  const manual = candidate.source === 'manual';
  const differs = Object.values(candidate.comparison).some(
    (value) => value === 'differs' || value === 'partly',
  );
  const rejection = data.answers.rejected.find(
    (row) => row.recording_id === candidate.recording_id,
  );
  const rows = [
    { key: 'artist', label: 'Artist', value: candidate.artist },
    { key: 'title', label: 'Title', value: candidate.title },
    { key: 'version', label: 'Version', value: candidate.version ?? 'None stated' },
    {
      key: 'duration',
      label: 'Duration',
      value: candidate.length_ms === null ? 'Not given' : formatClock(candidate.length_ms / 1000),
    },
  ] as const;
  const more = candidate.releases.length - RELEASES_SHOWN;

  return (
    <Card withBorder radius="md" padding="sm" role="group" aria-label={candidate.title}>
      <Stack gap="xs">
        {accepted && (
          <Badge color="teal" variant="light" radius="sm">
            Accepted
          </Badge>
        )}
        {rejected && (
          <Group justify="space-between" gap="xs">
            <Badge color="gray" variant="light" radius="sm">
              Not this one
            </Badge>
            {rejection && (
              <Button
                size="compact-xs"
                variant="default"
                disabled={answering.busy}
                onClick={() => answering.undo(rejection.id)}
              >
                Undo
              </Button>
            )}
          </Group>
        )}
        <Stack gap="xs" opacity={rejected ? 0.5 : 1}>
        {rows.map((row) => (
          <Group key={row.key} justify="space-between" wrap="nowrap" align="flex-start" gap="xs">
            <div style={{ minWidth: 0 }}>
              <Text size="xs" c="dimmed">
                {row.label}
              </Text>
              <Text size="sm">{row.value}</Text>
            </div>
            <AgreementBadge value={comparison[row.key]} />
          </Group>
        ))}
        {candidate.isrcs.length > 0 && <Text size="xs">ISRC: {candidate.isrcs.join(', ')}</Text>}
        {candidate.releases.length > 0 && (
          <div>
            <Text size="xs" c="dimmed">
              Releases seen
            </Text>
            <List size="xs">
              {candidate.releases.slice(0, RELEASES_SHOWN).map((release) => {
                const about = [
                  release.date,
                  [release.primary_type, ...(release.secondary_types ?? [])]
                    .filter(Boolean)
                    .join(' + '),
                ].filter(Boolean);
                return (
                  <List.Item key={release.id}>
                    {release.title}
                    {about.length > 0 && ` (${about.join(', ')})`}
                  </List.Item>
                );
              })}
            </List>
            {more > 0 && <Text size="xs">and {more.toLocaleString()} more</Text>}
          </div>
        )}
        <Text size="xs" c="dimmed">
          Found by {soundSearch ? `${SOURCE.sound},` : SOURCE[candidate.source]} on{' '}
          {new Date(candidate.fetched_at).toLocaleDateString()}
        </Text>
        {candidate.heard && candidate.source !== 'sound' && !soundSearch && (
          <Text size="xs" c="dimmed">
            Its sound matches too
          </Text>
        )}
        <Anchor size="sm" href={candidate.url} target="_blank" rel="noreferrer noopener">
          View on MusicBrainz
        </Anchor>
        </Stack>
        {manual && differs && open && (
          <Text size="sm">Some details differ from your file. Check before you accept.</Text>
        )}
        {open && !choosing && (
          <Group gap="xs">
            <Button size="xs" disabled={answering.busy} onClick={() => setChoosing(true)}>
              Accept
            </Button>
            {!manual && (
              <Button
                size="xs"
                variant="default"
                disabled={answering.busy}
                onClick={() =>
                  answering.answer({ answer: 'reject', recording_id: candidate.recording_id })
                }
              >
                Not this one
              </Button>
            )}
          </Group>
        )}
        {open && choosing && (
          <AcceptForm
            candidate={candidate}
            data={data}
            answering={answering}
            onCancel={() => setChoosing(false)}
          />
        )}
      </Stack>
    </Card>
  );
}
