import { useEffect, useRef, useState } from 'react';
import {
  Alert, Button, Card, Group, Loader, Pagination, Progress, SimpleGrid, Stack, Table, Text,
  Tabs, TextInput, Title, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, type ArtistRef, type LookupRequest, type MetadataState, type MetadataSummary,
} from '../api';
import { AcceptDialog } from '../components/AcceptDialog';
import { Albums } from '../components/Albums';
import { Artists } from '../components/Artists';
import { FileControls } from '../components/FileControls';
import { LookupDialog } from '../components/LookupDialog';
import { MetadataTrackDrawer } from '../components/MetadataTrackDrawer';
import { MetricCard } from '../components/MetricCard';
import { Problems } from '../components/Problems';
import {
  asPlayable, reasonWords, recordingName, STATE_LABEL, useMetadataSummary,
} from '../components/metadataText';
import { filename } from '../playback/describe';
import type { CatalogueTarget } from './CataloguePage';

/** What MusicBrainz said about the tracks, and the owner's answers. Nothing here changes a file. */

const STATES = Object.keys(STATE_LABEL) as MetadataState[];

export function MetadataPage({
  initialFile = null,
  onOpenProposals,
  onOpenCatalogue,
}: {
  initialFile?: string | null;
  onOpenProposals?: (proposalId?: string) => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
}) {
  const client = useQueryClient();
  const summary = useMetadataSummary();
  const [open, setOpen] = useState<string | null>(initialFile);
  // Held here because the track drawer and the problems both link to an artist.
  const [picked, setPicked] = useState<string | null>(null);
  const [artist, setArtist] = useState<ArtistRef | null>(null);
  const openArtist = (chosen: ArtistRef) => {
    setOpen(null);
    setArtist(chosen);
    setPicked('artists');
  };
  const enable = useMutation({
    mutationFn: ({ key, enabled }: { key: string; enabled: boolean }) =>
      api.setMetadataProvider(key, enabled),
    onSuccess: () => client.invalidateQueries({ queryKey: ['metadata-summary'] }),
  });

  // The lists and the open track follow the counts and a lookup's progress.
  const data = summary.data;
  const changed = data && JSON.stringify([data.counts, data.lookup?.job_id, data.lookup?.done]);
  const seen = useRef(changed);
  useEffect(() => {
    // Not on the first answer: the lists are only then being asked for.
    if (seen.current !== undefined && seen.current !== changed) {
      void client.invalidateQueries({ queryKey: ['metadata-files'] });
      void client.invalidateQueries({ queryKey: ['metadata-file'] });
      void client.invalidateQueries({ queryKey: ['album-summary'] });
      void client.invalidateQueries({ queryKey: ['albums'] });
      void client.invalidateQueries({ queryKey: ['metadata-problems'] });
      void client.invalidateQueries({ queryKey: ['metadata-problem-summary'] });
      void client.invalidateQueries({ queryKey: ['artist-summary'] });
      void client.invalidateQueries({ queryKey: ['artists'] });
      void client.invalidateQueries({ queryKey: ['artist'] });
      void client.invalidateQueries({ queryKey: ['artist-tracks'] });
    }
    seen.current = changed;
  }, [changed, client]);

  const enabled = data?.provider.enabled ?? false;
  const hasResults = !!data && STATES.some((key) => key !== 'not_looked_up' && data.counts[key] > 0);
  const setEnabled = (value: boolean) => {
    if (data) enable.mutate({ key: data.provider.key, enabled: value });
  };

  return (
    <Stack gap="md">
      <Title order={2}>Metadata</Title>
      {summary.error && (
        <Alert color="red" title="Could not load the metadata page">
          {summary.error.message}
        </Alert>
      )}
      {enable.error && <Alert color="red">{enable.error.message}</Alert>}
      {summary.isPending && <Loader />}

      {data && !enabled && (
        <Card withBorder radius="md" padding="md">
          <Stack gap="xs" align="flex-start">
            <Title order={4}>Look tracks up on MusicBrainz</Title>
            <Text size="sm">
              MusicBrainz is a free, open music encyclopaedia. If you turn this on, TrackLedger asks
              it about the tracks you choose.
            </Text>
            <Text size="sm">
              <b>Sent to musicbrainz.org:</b> artist, title and approximate duration, or the
              MusicBrainz ID or ISRC already in the file; and TrackLedger&apos;s name, version and
              project address. MusicBrainz also sees your internet address.
            </Text>
            <Text size="sm">
              <b>Never sent:</b> your audio, file names, folders, or anything about you.
            </Text>
            <Text size="sm">
              Nothing is sent until you start a lookup. You can turn this off at any time.
            </Text>
            <Button loading={enable.isPending} onClick={() => setEnabled(true)}>
              Turn on MusicBrainz
            </Button>
          </Stack>
        </Card>
      )}

      {data?.lookup && <Running lookup={data.lookup} />}

      {data && (
        <Sections
          summary={data}
          looked={enabled || hasResults}
          picked={picked}
          onPick={setPicked}
          artist={artist}
          onArtist={setArtist}
          onOpenArtist={openArtist}
          onOpen={setOpen}
          onOpenProposals={onOpenProposals}
          onOpenCatalogue={onOpenCatalogue}
        />
      )}

      {enabled && (
        <Group gap="xs">
          <Button variant="default" loading={enable.isPending} onClick={() => setEnabled(false)}>
            Turn off MusicBrainz
          </Button>
          <Text size="sm" c="dimmed">
            What was found is kept.
          </Text>
        </Group>
      )}
      <MetadataTrackDrawer
        fileId={open}
        onClose={() => setOpen(null)}
        onOpenProposals={onOpenProposals}
        onOpenArtist={openArtist}
      />
    </Stack>
  );
}

function Sections({
  summary,
  looked,
  picked,
  onPick,
  artist,
  onArtist,
  onOpenArtist,
  onOpen,
  onOpenProposals,
  onOpenCatalogue,
}: {
  summary: MetadataSummary;
  /** There are lookups to show, or one can be started. */
  looked: boolean;
  /** Null until a tab is picked, so that turning the provider on brings the tracks forward. */
  picked: string | null;
  onPick: (tab: string | null) => void;
  artist: ArtistRef | null;
  onArtist: (artist: ArtistRef | null) => void;
  onOpenArtist: (artist: ArtistRef) => void;
  onOpen: (fileId: string) => void;
  onOpenProposals?: (proposalId?: string) => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
}) {
  const [state, setState] = useState<MetadataState>('not_looked_up');

  return (
    <>
      <Alert color="blue">
        Your answers become proposals at the next simulation. Nothing here changes a file.
      </Alert>
      <Tabs
        value={picked ?? (looked ? 'tracks' : 'problems')}
        onChange={onPick}
        keepMounted={false}
      >
        <Tabs.List mb="md">
          {looked && <Tabs.Tab value="tracks">Tracks</Tabs.Tab>}
          {looked && <Tabs.Tab value="albums">Albums</Tabs.Tab>}
          {looked && <Tabs.Tab value="artists">Artists</Tabs.Tab>}
          <Tabs.Tab value="problems">Problems</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="tracks">
          <Stack gap="md">
            <SimpleGrid cols={{ base: 2, sm: 4 }} spacing="md">
              {STATES.map((key) => (
                <MetricCard
                  key={key}
                  metric={{
                    key,
                    label: STATE_LABEL[key],
                    state: 'ok',
                    count: summary.counts[key],
                    detail: null,
                    filter: key,
                  }}
                  onOpen={() => setState(key)}
                />
              ))}
            </SimpleGrid>
            <Tracks key={state} state={state} summary={summary} onOpen={onOpen} />
          </Stack>
        </Tabs.Panel>
        <Tabs.Panel value="albums">
          <Albums summary={summary} onOpen={onOpen} onOpenProposals={onOpenProposals} />
        </Tabs.Panel>
        <Tabs.Panel value="artists">
          <Artists
            summary={summary}
            artist={artist}
            onArtist={onArtist}
            onOpen={onOpen}
            onOpenProposals={onOpenProposals && (() => onOpenProposals())}
          />
        </Tabs.Panel>
        <Tabs.Panel value="problems">
          <Problems
            onOpen={onOpen}
            onOpenArtist={onOpenArtist}
            onOpenProposals={onOpenProposals && (() => onOpenProposals())}
            onOpenCatalogue={onOpenCatalogue}
          />
        </Tabs.Panel>
      </Tabs>
    </>
  );
}

function Running({ lookup }: { lookup: NonNullable<MetadataSummary['lookup']> }) {
  const client = useQueryClient();
  const stop = useMutation({
    mutationFn: () => api.cancelJob(lookup.job_id),
    onSuccess: () => client.invalidateQueries({ queryKey: ['metadata-summary'] }),
  });
  const { done, total } = lookup;
  const stopping = lookup.state === 'cancel_requested';
  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="xs">
        <Group justify="space-between" gap="xs">
          <Text size="sm">
            {total
              ? `${(done ?? 0).toLocaleString()} of ${total.toLocaleString()} tracks`
              : 'Waiting to start'}
          </Text>
          <Button
            variant="light"
            size="xs"
            loading={stop.isPending}
            disabled={stopping}
            onClick={() => stop.mutate()}
          >
            {stopping ? 'Stopping' : 'Stop'}
          </Button>
        </Group>
        <Progress
          aria-label="Lookup progress"
          value={total ? Math.min(100, (100 * (done ?? 0)) / total) : 100}
          animated={!total}
        />
        {stop.error && <Alert color="red">{stop.error.message}</Alert>}
      </Stack>
    </Card>
  );
}

function Tracks({
  state,
  summary,
  onOpen,
}: {
  state: MetadataState;
  summary: MetadataSummary;
  onOpen: (fileId: string) => void;
}) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [lookup, setLookup] = useState<LookupRequest | null>(null);
  const [accepting, setAccepting] = useState(false);
  const filter = { state, search, page, page_size: 50 };
  const { data, error, isPending } = useQuery({
    queryKey: ['metadata-files', filter],
    queryFn: () => api.metadataFiles(filter),
    placeholderData: (previous) => previous,
  });
  if (data && page > Math.max(1, data.pages)) setPage(Math.max(1, data.pages));
  const count = summary.counts[state];
  const offered =
    summary.provider.enabled && (state === 'not_looked_up' || state === 'out_of_date') && count > 0;

  return (
    <Stack gap="sm">
      <Title order={3}>{STATE_LABEL[state]}</Title>
      {offered && (
        <Group gap="xs">
          <Button
            disabled={summary.lookup !== null}
            onClick={() => setLookup({ scope: 'state', state })}
          >
            Look up {count.toLocaleString()} {count === 1 ? 'track' : 'tracks'}
          </Button>
          {summary.lookup && (
            <Text size="sm" c="dimmed">
              A lookup is already running
            </Text>
          )}
        </Group>
      )}
      <TextInput
        label="Search"
        placeholder="artist, title, album or path"
        value={search}
        onChange={(event) => {
          setSearch(event.currentTarget.value);
          setPage(1);
        }}
        maw={320}
      />
      {state === 'matched' && data && data.total > 0 && (
        <Group>
          <Button onClick={() => setAccepting(true)}>
            {data.total === 1
              ? 'Accept this match'
              : `Accept these ${data.total.toLocaleString()} matches`}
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
            {data.total.toLocaleString()} {data.total === 1 ? 'track' : 'tracks'}
          </Text>
          <Card withBorder radius="md" padding={0}>
            <Table.ScrollContainer minWidth={720}>
              <Table highlightOnHover stickyHeader style={{ overflowWrap: 'anywhere' }}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th w={90}>Play</Table.Th>
                    <Table.Th>Artist</Table.Th>
                    <Table.Th>Title</Table.Th>
                    <Table.Th>Reason</Table.Th>
                    <Table.Th>Best candidate</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {data.files.map((file) => (
                    <Table.Tr
                      key={file.file_id}
                      style={{ cursor: 'pointer' }}
                      onClick={() => onOpen(file.file_id)}
                    >
                      <Table.Td>
                        <FileControls file={asPlayable(file)} />
                      </Table.Td>
                      <Table.Td>{file.artist ?? '—'}</Table.Td>
                      <Table.Td>
                        {/* A button so the track can be opened from the keyboard. */}
                        <UnstyledButton fz="sm">
                          {file.title ?? filename(file.relative_path)}
                        </UnstyledButton>
                      </Table.Td>
                      <Table.Td>{reasonWords(file.state, file.reason) || '—'}</Table.Td>
                      <Table.Td>{file.best ? recordingName(file.best) : '—'}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            {data.files.length === 0 && (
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
      <LookupDialog request={lookup} onClose={() => setLookup(null)} />
      <AcceptDialog search={accepting ? search : null} onClose={() => setAccepting(false)} />
    </Stack>
  );
}
