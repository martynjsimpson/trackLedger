import { useEffect, useRef, useState } from 'react';
import {
  Alert, Anchor, Button, Card, Checkbox, Group, Loader, Modal, Pagination, SegmentedControl,
  Stack, Table, Text, TextInput, Title, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, ApiError, type ArtistChoice, type ArtistDetail, type ArtistRef, type ArtistSpelling,
  type SpellingChoice,
} from '../api';
import { filename } from '../playback/describe';

/** One artist: how they are written, the name to use, and every track affected. */

const SOURCES: Record<ArtistSpelling['sources'][number], string> = {
  file: 'In your files',
  credit: 'As credited',
  provider: "MusicBrainz's name",
};

/** Which tracks are listed: all of the artist's, or those written one way. */
interface Shown {
  spelling: string;
  unmatched: boolean;
}

const ALL: Shown = { spelling: '', unmatched: false };

const counted = (count: number) =>
  `${count.toLocaleString()} ${count === 1 ? 'track' : 'tracks'}`;

/** Case, punctuation and accents do not count; only on Latin letters is a mark an accent. */
const letters = (value: string) =>
  value
    .normalize('NFD')
    .replace(/(\p{Script=Latin})\p{M}+/gu, '$1')
    .replace(/[^\p{L}\p{M}\p{N}]/gu, '')
    .toLowerCase() || value.trim();

export function ArtistView({
  artist,
  onBack,
  onOpen,
  onOpenProposals,
}: {
  artist: ArtistRef;
  onBack: () => void;
  onOpen: (fileId: string) => void;
  onOpenProposals?: () => void;
}) {
  const { data, error } = useQuery({
    queryKey: ['artist', artist.provider, artist.artist_id],
    queryFn: () => api.artist(artist),
  });
  const [shown, setShown] = useState<Shown>(ALL);
  // What to say after a change, kept while the form below starts again.
  const [notice, setNotice] = useState<string | null>(null);
  // The link that led here may have been far down the page.
  const top = useRef<HTMLDivElement>(null);
  useEffect(() => {
    // Braces: Chrome returns a promise here, and React would call it when closing.
    top.current?.scrollIntoView?.({ block: 'start' });
  }, []);

  return (
    <Stack
      ref={top}
      gap="md"
      // Clear of the header when scrolled to.
      style={{ overflowWrap: 'anywhere', scrollMarginTop: 72 }}
    >
      <Group>
        <Button variant="default" size="compact-sm" onClick={onBack}>
          Back to artists
        </Button>
      </Group>
      {error && (
        <Alert color="red" title="Could not load the artist">
          {error.message}
        </Alert>
      )}
      {!data && !error && <Loader />}
      {data && (
        <>
          <Stack gap={2}>
            <Title order={3}>{data.name}</Title>
            {data.disambiguation && (
              <Text size="sm" c="dimmed">
                {data.disambiguation}
              </Text>
            )}
            <Text size="sm">
              <Anchor inherit href={data.url} target="_blank" rel="noreferrer noopener">
                On MusicBrainz
              </Anchor>
              {data.name !== data.provider_name && `, as ${data.provider_name}`}
            </Text>
            {data.shares_name && <Text size="sm">Another artist has the same name.</Text>}
            <Text size="sm">
              {counted(data.tracks)}.
              {data.not_found > 0 &&
                ` ${data.not_found.toLocaleString()} left alone: the name was not found in the tags.`}
            </Text>
          </Stack>
          {data.behind && !notice && (
            <Alert color="yellow">Something has changed since the last simulation.</Alert>
          )}
          {notice && (
            <Alert color="blue">
              <Group gap="xs">
                <Text size="sm">{notice}</Text>
                {onOpenProposals && (
                  <Button size="compact-sm" variant="light" onClick={onOpenProposals}>
                    Go to Proposals
                  </Button>
                )}
              </Group>
            </Alert>
          )}
          <Choice
            key={data.mapping?.id ?? ''}
            data={data}
            onShow={setShown}
            onNotice={setNotice}
          />
          <Tracks
            key={`${shown.spelling} ${shown.unmatched}`}
            artist={artist}
            shown={shown}
            onShowAll={() => setShown(ALL)}
            onOpen={onOpen}
          />
          <History history={data.history} />
        </>
      )}
    </Stack>
  );
}

/** What is chosen for this artist, and the form that changes it. */
function Choice({
  data,
  onShow,
  onNotice,
}: {
  data: ArtistDetail;
  onShow: (shown: Shown) => void;
  onNotice: (notice: string | null) => void;
}) {
  const client = useQueryClient();
  const { mapping } = data;
  const [name, setName] = useState(mapping?.name ?? data.provider_name);
  const [picked, setPicked] = useState<Record<string, SpellingChoice>>({});
  const [ticked, setTicked] = useState<Record<string, boolean>>({});
  const [confirming, setConfirming] = useState<ArtistChoice | null>(null);
  const [stopping, setStopping] = useState(false);

  const choiceFor = (row: ArtistSpelling): SpellingChoice =>
    picked[row.spelling] ??
    (row.action === 'change' || row.action === 'keep'
      ? row.action
      : letters(row.spelling) === letters(name)
        ? 'change'
        : row.default);
  const others = data.spellings.filter((row) => row.spelling !== name.trim());
  const listed = new Set(data.unmatched.map((row) => row.spelling));
  const choice: ArtistChoice = {
    name,
    change: others.filter((row) => choiceFor(row) === 'change').map((row) => row.spelling),
    keep: others.filter((row) => choiceFor(row) === 'keep').map((row) => row.spelling),
    unmatched: [
      ...data.unmatched
        .filter((row) => !row.shared && (ticked[row.spelling] ?? row.chosen))
        .map((row) => row.spelling),
      // No track is written this way just now, so the earlier tick stands.
      ...(mapping?.unmatched.filter((spelling) => !listed.has(spelling)) ?? []),
    ],
  };

  const saved = (next: ArtistDetail, notice: string) => {
    client.setQueryData(['artist', data.provider, data.artist_id], next);
    onNotice(notice);
    for (const key of [
      'artist-summary', 'artists', 'artist-tracks', 'proposal-summary', 'proposals',
      'metadata-problem-summary', 'metadata-problems', 'metadata-file',
    ]) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  };
  const undo = useMutation({
    mutationFn: (id: string) => api.undoArtist(data, id),
    onSuccess: (next) => saved(next, 'Simulate to update the proposals.'),
    // A refusal means it changed elsewhere.
    onError: () => client.invalidateQueries({ queryKey: ['artist'] }),
  });

  return (
    <Stack gap="md">
      {mapping && (
        <Stack gap="xs" align="flex-start">
          <Text size="sm">
            You chose <b>{mapping.name}</b>.
          </Text>
          {stopping ? (
            <Alert color="yellow">
              <Stack gap="xs" align="flex-start">
                <Text size="sm">Its proposals and their approvals will stop counting.</Text>
                <Group gap="xs">
                  <Button
                    size="compact-sm"
                    loading={undo.isPending}
                    onClick={() => undo.mutate(mapping.id)}
                  >
                    Stop
                  </Button>
                  <Button size="compact-sm" variant="default" onClick={() => setStopping(false)}>
                    Cancel
                  </Button>
                </Group>
              </Stack>
            </Alert>
          ) : (
            <Button size="compact-sm" variant="default" onClick={() => setStopping(true)}>
              Stop using this name
            </Button>
          )}
          {undo.error && <Alert color="red">{undo.error.message}</Alert>}
        </Stack>
      )}
      <TextInput
        label="Name to use"
        value={name}
        onChange={(event) => setName(event.currentTarget.value)}
        maw={420}
      />
      <Card withBorder radius="md" padding={0}>
        <Table verticalSpacing="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Spelling</Table.Th>
              <Table.Th ta="right" style={{ whiteSpace: 'nowrap' }}>
                Tracks
              </Table.Th>
              <Table.Th>What to do</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {data.spellings.map((row) => (
              <Table.Tr key={row.spelling}>
                <Table.Td>
                  <Text size="sm" fw={600} style={{ whiteSpace: 'pre-wrap' }}>
                    {row.spelling}
                  </Text>
                  <Text size="xs" c="dimmed">
                    {row.sources.map((source) => SOURCES[source]).join(', ')}
                  </Text>
                  {row.action === 'new' && (
                    <Text size="xs" c="yellow">
                      New spelling
                    </Text>
                  )}
                </Table.Td>
                <Table.Td ta="right">
                  {row.tracks > 0 ? (
                    <Button
                      variant="subtle"
                      size="compact-sm"
                      aria-label={`${row.spelling}: ${counted(row.tracks)}`}
                      onClick={() => onShow({ spelling: row.spelling, unmatched: false })}
                    >
                      {row.tracks.toLocaleString()}
                    </Button>
                  ) : (
                    <Text size="sm">0</Text>
                  )}
                </Table.Td>
                <Table.Td>
                  {row.spelling === name.trim() ? (
                    <Text size="sm" c="dimmed">
                      The name
                    </Text>
                  ) : (
                    <SegmentedControl
                      size="xs"
                      aria-label={`${row.spelling}: change or keep`}
                      data={[
                        { value: 'change', label: 'Change' },
                        { value: 'keep', label: 'Keep' },
                      ]}
                      value={choiceFor(row)}
                      onChange={(value) =>
                        setPicked({ ...picked, [row.spelling]: value })
                      }
                    />
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Card>
      {data.unmatched.length > 0 && (
        <Stack gap="xs">
          <Title order={4}>Tracks without an accepted match</Title>
          {data.unmatched.map((row) => (
            <Group key={row.spelling} gap="xs" align="flex-start">
              {row.shared ? (
                <Text size="sm">
                  Another artist is also written {row.spelling}, so those tracks are left alone.
                </Text>
              ) : (
                <Checkbox
                  label={`${counted(row.tracks)} ${row.tracks === 1 ? 'is' : 'are'} also written ${row.spelling}. Tick this only if ${row.tracks === 1 ? 'it is' : 'they are'} by this artist.`}
                  checked={ticked[row.spelling] ?? row.chosen}
                  onChange={(event) =>
                    setTicked({ ...ticked, [row.spelling]: event.currentTarget.checked })
                  }
                />
              )}
              <Button
                size="compact-xs"
                variant="subtle"
                aria-label={`See tracks written ${row.spelling}`}
                onClick={() => onShow({ spelling: row.spelling, unmatched: true })}
              >
                See them
              </Button>
            </Group>
          ))}
        </Stack>
      )}
      <Group>
        <Button
          disabled={!name.trim()}
          onClick={() => {
            onNotice(null);
            setConfirming(choice);
          }}
        >
          Preview
        </Button>
      </Group>
      <Modal opened={confirming !== null} onClose={() => setConfirming(null)} title={`Use ${confirming?.name.trim() ?? ''}`}>
        {confirming && (
          <Confirm
            artist={data}
            choice={confirming}
            onClose={() => setConfirming(null)}
            onSaved={(next) => {
              setConfirming(null);
              saved(next, 'Simulate to turn this into proposals.');
            }}
          />
        )}
      </Modal>
    </Stack>
  );
}

function Confirm({
  artist,
  choice,
  onClose,
  onSaved,
}: {
  artist: ArtistRef;
  choice: ArtistChoice;
  onClose: () => void;
  onSaved: (next: ArtistDetail) => void;
}) {
  const preview = useQuery({
    queryKey: ['artist-preview', artist.artist_id, choice],
    queryFn: () => api.previewArtist(artist, choice),
    // Stale numbers must not be offered as what saving would do.
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const save = useMutation({
    mutationFn: (seen: string) => api.saveArtist(artist, choice, seen),
    onSuccess: onSaved,
    // The tracks changed since they were counted: count them again.
    onError: (error) => {
      if (error instanceof ApiError && error.status === 409) void preview.refetch();
    },
  });
  const data = preview.data;
  const error = preview.error ?? save.error;

  return (
    <Stack gap="sm" style={{ overflowWrap: 'anywhere' }}>
      {preview.isPending && <Loader />}
      {data && (
        <>
          <Text size="sm">
            {counted(data.to_change)} will get a proposal at the next simulation. Tracks added later can
            get one too.
            {data.approvals_replaced > 0 &&
              (data.approvals_replaced === 1
                ? ' 1 approval will be replaced and needs approving again.'
                : ` ${data.approvals_replaced.toLocaleString()} approvals will be replaced and need approving again.`)}
          </Text>
          {data.to_change_unmatched > 0 && (
            <Text size="sm">
              {data.to_change_unmatched.toLocaleString()} of them{' '}
              {data.to_change_unmatched === 1 ? 'has' : 'have'} no accepted match.
            </Text>
          )}
          {data.kept > 0 && <Text size="sm">Kept as written: {counted(data.kept)}.</Text>}
          <Text size="xs" c="dimmed">
            Values you typed or locked stay, so there may be fewer proposals.
          </Text>
        </>
      )}
      {error && <Alert color="red">{error.message}</Alert>}
      <Group justify="flex-end">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button
          loading={save.isPending}
          disabled={!data || preview.isFetching}
          onClick={() => data && save.mutate(data.seen)}
        >
          Use this name
        </Button>
      </Group>
    </Stack>
  );
}

function Tracks({
  artist,
  shown,
  onShowAll,
  onOpen,
}: {
  artist: ArtistRef;
  shown: Shown;
  onShowAll: () => void;
  onOpen: (fileId: string) => void;
}) {
  const [page, setPage] = useState(1);
  const filter = { ...shown, page };
  const { data, error, isPending } = useQuery({
    queryKey: ['artist-tracks', artist.provider, artist.artist_id, filter],
    queryFn: () => api.artistTracks(artist, filter),
    placeholderData: (previous) => previous,
  });
  if (data && page > Math.max(1, data.pages)) setPage(Math.max(1, data.pages));
  // The list is below the button that narrowed it.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (shown.spelling) heading.current?.scrollIntoView?.({ block: 'nearest' });
  }, [shown.spelling]);

  return (
    <Stack gap="sm">
      <Title ref={heading} order={4}>
        {shown.spelling ? `Tracks written ${shown.spelling}` : 'Tracks'}
      </Title>
      {shown.spelling && (
        <Group>
          <Button size="compact-sm" variant="default" onClick={onShowAll}>
            Show all tracks
          </Button>
        </Group>
      )}
      {error && (
        <Alert color="red" title="Could not load the tracks">
          {error.message}
        </Alert>
      )}
      {isPending && <Loader />}
      {data && (
        <>
          <Text size="sm" c="dimmed">
            {counted(data.total)}
          </Text>
          <Card withBorder radius="md" padding={0}>
            <Table highlightOnHover>
              <Table.Tbody>
                {data.tracks.map((track) => (
                  <Table.Tr
                    key={track.file_id}
                    style={{ cursor: 'pointer' }}
                    onClick={() => onOpen(track.file_id)}
                  >
                    <Table.Td>
                      <Stack gap={4} align="flex-start">
                        {/* A button so the track can be opened from the keyboard. */}
                        <UnstyledButton fz="sm" fw={600}>
                          {track.artist ?? '—'} - {track.title ?? filename(track.relative_path)}
                        </UnstyledButton>
                        <Text size="xs" c="dimmed">
                          {track.relative_path}
                        </Text>
                        {track.album_artist && (
                          <Text size="xs">Album artist: {track.album_artist}</Text>
                        )}
                        {track.match ? (
                          <Text size="xs">
                            Match:{' '}
                            <Anchor
                              inherit
                              href={track.match.url}
                              target="_blank"
                              rel="noreferrer noopener"
                              onClick={(event) => event.stopPropagation()}
                            >
                              {track.match.credit} - {track.match.title}
                            </Anchor>
                          </Text>
                        ) : (
                          <Text size="xs">No accepted match</Text>
                        )}
                        {track.match && track.spellings.length === 0 && (
                          <Text size="xs" c="yellow">
                            Name not found in the tags
                          </Text>
                        )}
                      </Stack>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            {data.tracks.length === 0 && (
              <Text p="lg" c="dimmed" ta="center" size="sm">
                No tracks here.
              </Text>
            )}
          </Card>
          {data.pages > 1 && (
            <Group justify="center">
              <Pagination
                value={page}
                onChange={setPage}
                total={data.pages}
                siblings={1}
                getControlProps={(control) => ({ 'aria-label': control })}
              />
            </Group>
          )}
        </>
      )}
    </Stack>
  );
}

function History({ history }: { history: ArtistDetail['history'] }) {
  const ended = history.filter((row) => row.revoked_at);
  if (ended.length === 0) return null;
  return (
    <Stack gap={2}>
      <Title order={4}>Earlier choices</Title>
      {ended.map((row) => (
        <Text key={row.id} size="sm">
          {row.name}, chosen {new Date(row.decided_at).toLocaleString()},{' '}
          {row.revoke_reason === 'replaced' ? 'replaced' : 'stopped'}{' '}
          {new Date(row.revoked_at ?? '').toLocaleString()}
        </Text>
      ))}
    </Stack>
  );
}
