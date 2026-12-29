import { useState } from 'react';
import { Alert, Anchor, Badge, Button, Card, Group, Stack, Text, Title } from '@mantine/core';
import type { AlbumDetail, AlbumState, MetadataDetail, Release, ReleaseField } from '../api';
import { type Answering, UNDO_NOTE } from './MetadataAnswers';
import { ALBUM_STATE_LABEL, CHANGED_SINCE_ANSWER, releaseName } from './metadataText';
import { fieldLabel } from './proposalText';

/** The album part of one track: where it stands, the releases, and the owner's choice. */

const CHOOSABLE: AlbumState[] = [
  'clear', 'review', 'unresolved', 'chosen', 'left_blank', 'needs_another_look',
];

const FIND: Partial<Record<AlbumState, string>> = {
  to_find: 'Find album',
  out_of_date: 'Find album again',
  unresolved: 'Search again',
  has_album: 'Find another album',
};

export function AlbumSection({
  data,
  album,
  answering,
  onFind,
  busy,
  onOpenProposals,
}: {
  data: MetadataDetail;
  album: AlbumDetail;
  answering: Answering;
  /** Absent while MusicBrainz is off. */
  onFind?: () => void;
  busy: boolean;
  onOpenProposals?: (proposalId?: string) => void;
}) {
  const { answer, suggestion, proposal_id: proposal } = album;
  const choosable = CHOOSABLE.includes(album.state);
  const releases = choosable
    ? [
        ...(suggestion ? [suggestion] : []),
        ...album.alternatives.filter((other) => other.release_id !== suggestion?.release_id),
      ]
    : [];
  // A typed album is the answer until it is withdrawn.
  const typed = Boolean(data.answers.fields.album?.value);
  const find = typed ? undefined : FIND[album.state];

  return (
    <Card withBorder radius="md" padding="sm" role="group" aria-label="Album">
      <Stack gap="xs" align="flex-start">
        <Title order={5}>Album</Title>
        <Text size="sm">
          <b>{ALBUM_STATE_LABEL[album.state]}</b>
          {album.reason_text && `: ${album.reason_text}`}
        </Text>
        {answering.error && <Alert color="red">{answering.error.message}</Alert>}
        {answer && (
          <Stack gap="xs" align="flex-start" role="status">
            {answer.id === null ? (
              <Text size="sm">
                Chosen by {answer.rule ? `your rule ${answer.rule.name}` : 'a rule of yours'}
                {answer.release && `: ${releaseName(answer.release)}`}. To stop it for this track,
                choose another release or leave the album blank.
              </Text>
            ) : (
            <Text size="sm">
              {answer.answer === 'no_album'
                ? 'You left the album blank.'
                : `You chose ${answer.release ? releaseName(answer.release) : 'a release'}.`}
            </Text>
            )}
            <Text size="xs" c="dimmed">
              {new Date(answer.decided_at).toLocaleString()}
            </Text>
            {answer.needs_look && <Text size="sm">{CHANGED_SINCE_ANSWER}</Text>}
            {answer.id !== null && (
              <Group gap="xs">
                {answer.needs_look && answer.answer === 'album' && (
                  <Button
                    size="xs"
                    disabled={answering.busy}
                    onClick={() => answer.id && answering.stillRight(answer.id)}
                  >
                    Still right
                  </Button>
                )}
                <Button
                  size="xs"
                  variant="default"
                  disabled={answering.busy}
                  onClick={() => answer.id && answering.undo(answer.id)}
                >
                  Undo
                </Button>
              </Group>
            )}
            {onOpenProposals && (
              <Anchor component="button" type="button" size="sm" onClick={() => onOpenProposals()}>
                Simulate to turn this into proposals
              </Anchor>
            )}
            {answer.id !== null && (
              <Text size="xs" c="dimmed">
                Undo: {UNDO_NOTE}
              </Text>
            )}
          </Stack>
        )}
        {proposal && onOpenProposals && (
          <Button size="xs" variant="light" onClick={() => onOpenProposals(proposal)}>
            See the proposal
          </Button>
        )}
        {find && onFind && (
          <Group gap="xs">
            <Button size="xs" variant="light" disabled={busy} onClick={onFind}>
              {find}
            </Button>
            {busy && (
              <Text size="sm" c="dimmed">
                A lookup is already running
              </Text>
            )}
          </Group>
        )}
        {releases.map((release) => (
          <ReleaseCard
            key={release.release_id}
            release={release}
            suggested={release.release_id === suggestion?.release_id}
            chosen={release.release_id === answer?.release?.release_id}
            data={data}
            answering={answering}
          />
        ))}
        {releases.length > 0 && album.release_count > releases.length && (
          <Text size="xs" c="dimmed">
            {album.release_count.toLocaleString()} releases on MusicBrainz. Not all are listed.
          </Text>
        )}
        {choosable && answer?.answer !== 'no_album' && (
          <Button
            size="xs"
            variant="default"
            disabled={answering.busy}
            onClick={() => answering.answer({ answer: 'no_album' })}
          >
            Leave the album blank
          </Button>
        )}
      </Stack>
    </Card>
  );
}

const FIELDS: ReleaseField[] = ['album', 'album_artist', 'year', 'track_number', 'disc_number'];

const replaced = (release: Release, field: ReleaseField) => {
  const { compared } = release.offer[field];
  return compared === 'spelling' || compared === 'different';
};

function ReleaseCard({
  release,
  suggested,
  chosen,
  data,
  answering,
}: {
  release: Release;
  suggested: boolean;
  chosen: boolean;
  data: MetadataDetail;
  answering: Answering;
}) {
  const [choosing, setChoosing] = useState(false);
  const disc = release.disc !== null && release.disc > 1 ? `disc ${release.disc}, ` : '';
  const about = [
    [release.primary_type, ...release.secondary_types].filter(Boolean).join(' + '),
    release.date,
    release.country,
    release.format,
    release.track !== null && `${disc}track ${release.track}`,
  ].filter(Boolean);

  return (
    <Card withBorder radius="md" padding="xs" w="100%" role="group" aria-label={release.title}>
      <Stack gap={4} align="flex-start">
        {(suggested || chosen) && (
          <Badge color={chosen ? 'teal' : 'gray'} variant="light" radius="sm">
            {chosen ? 'Chosen' : 'Suggested'}
          </Badge>
        )}
        <Text size="sm" fw={600}>
          {release.title}
        </Text>
        {release.credit && <Text size="xs">{release.credit}</Text>}
        {about.length > 0 && <Text size="xs">{about.join(', ')}</Text>}
        <Anchor size="xs" href={release.url} target="_blank" rel="noreferrer noopener">
          View on MusicBrainz
        </Anchor>
        {!chosen && !choosing && (
          <Button
            size="xs"
            variant={suggested ? 'filled' : 'default'}
            disabled={answering.busy}
            onClick={() => setChoosing(true)}
          >
            Use this release
          </Button>
        )}
        {!chosen && choosing && (
          <>
            {FIELDS.map((field) => {
              const { value, compared } = release.offer[field];
              return (
                value !== null && (
                  <Text key={field} size="xs">
                    {fieldLabel(field)}: <b>{value}</b>
                    {replaced(release, field) && ` (yours: ${data.current[field] ?? 'not set'})`}
                    {compared === 'same' && ' (already there)'}
                  </Text>
                )
              );
            })}
            {release.offer.track_number.value === null && (
              <Text size="xs">The track number is not known. It will not be filled in.</Text>
            )}
            {FIELDS.some((field) => replaced(release, field)) && (
              <Text size="xs">These five values come from one release, so they change together.</Text>
            )}
            <Group gap="xs">
              <Button
                size="xs"
                loading={answering.busy}
                onClick={() =>
                  answering.answer({ answer: 'album', release_id: release.release_id }, () =>
                    setChoosing(false),
                  )
                }
              >
                Use this release
              </Button>
              <Button size="xs" variant="default" onClick={() => setChoosing(false)}>
                Cancel
              </Button>
            </Group>
          </>
        )}
      </Stack>
    </Card>
  );
}
