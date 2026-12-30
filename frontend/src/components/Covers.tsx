import { useEffect, useRef, useState } from 'react';
import {
  Alert, Button, Card, Group, Loader, Pagination, SimpleGrid, Stack, Table, Text, TextInput,
  Title, UnstyledButton,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, type CoverState, type LookupRequest, type MetadataSummary } from '../api';
import { filename } from '../playback/describe';
import { AcceptDialog } from './AcceptDialog';
import { CoverImage, dimensions } from './CoverImage';
import { LookupDialog } from './LookupDialog';
import { MetricCard } from './MetricCard';
import { COVER_STATE_LABEL } from './metadataText';

/** Covers for tracks with a chosen release: the counts, one state's tracks and the bulk steps. */

const STATES = Object.keys(COVER_STATE_LABEL) as CoverState[];

interface Opening {
  onOpen: (fileId: string) => void;
  onOpenProposals?: (proposalId: string) => void;
}

export function Covers({
  summary,
  initialState = '',
  ...opening
}: {
  summary: MetadataSummary;
  /** The list another page asked for. */
  initialState?: string;
} & Opening) {
  const counts = useQuery({ queryKey: ['cover-summary'], queryFn: api.coverSummary });
  // A card pressed again starts its list afresh, so the list holds what the card counts.
  const [picked, setPicked] = useState<{ state: CoverState; times: number }>(() => {
    const asked = STATES.find((key) => key === initialState);
    return { state: asked ?? 'to_find', times: asked ? 1 : 0 };
  });
  const data = counts.data;

  if (counts.error) {
    return (
      <Alert color="red" title="Could not load the covers">
        {counts.error.message}
      </Alert>
    );
  }
  if (!data) return <Loader />;
  const unchosen = data.no_release > 0 && (
    <Text size="sm">
      {data.no_release === 1
        ? '1 track has no cover and no chosen release. Choose its album first.'
        : `${data.no_release.toLocaleString()} tracks have no cover and no chosen release. Choose their album first.`}
    </Text>
  );
  if (STATES.every((key) => data.counts[key] === 0)) {
    return (
      unchosen || (
        <Text size="sm">
          Choose albums first. A cover is only looked for once the release is settled.
        </Text>
      )
    );
  }

  return (
    <Stack gap="md">
      <SimpleGrid cols={{ base: 2, sm: 4 }} spacing="md">
        {STATES.map((key) => (
          <MetricCard
            key={key}
            metric={{
              key,
              label: COVER_STATE_LABEL[key],
              state: 'ok',
              count: data.counts[key],
              detail: null,
              filter: key,
            }}
            onOpen={() => setPicked((now) => ({ state: key, times: now.times + 1 }))}
          />
        ))}
      </SimpleGrid>
      {unchosen}
      <CoverTracks
        key={`${picked.state} ${picked.times}`}
        state={picked.state}
        reveal={picked.times > 0}
        count={data.counts[picked.state]}
        summary={summary}
        {...opening}
      />
    </Stack>
  );
}

function CoverTracks({
  state,
  reveal,
  count,
  summary,
  onOpen,
  onOpenProposals,
}: {
  state: CoverState;
  /** A card was pressed, so the list is brought into view. */
  reveal: boolean;
  count: number;
  summary: MetadataSummary;
} & Opening) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [lookup, setLookup] = useState<LookupRequest | null>(null);
  const [adding, setAdding] = useState(false);
  const filter = { state, search, page, page_size: 50 };
  const { data, error, isPending } = useQuery({
    queryKey: ['covers', filter],
    queryFn: () => api.covers(filter),
    placeholderData: (previous) => previous,
  });
  if (data && page > Math.max(1, data.pages)) setPage(Math.max(1, data.pages));
  // The cards fill a phone's screen.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    // Braces: Chrome returns a promise here, and React would call it when closing.
    if (reveal) heading.current?.scrollIntoView?.({ block: 'start' });
  }, [reveal]);
  const findable = state === 'to_find' || state === 'failed' || state === 'not_found';
  const tracks = `${count.toLocaleString()} ${count === 1 ? 'track' : 'tracks'}`;

  return (
    <Stack gap="sm">
      <Title ref={heading} order={3}>
        {COVER_STATE_LABEL[state]}
      </Title>
      {findable && summary.covers.enabled && count > 0 && (
        <Group gap="xs">
          <Button
            disabled={summary.lookup !== null}
            onClick={() => setLookup({ scope: 'state', state, question: 'cover' })}
          >
            Find covers for {tracks}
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
      {state === 'ready' && data && data.total > 0 && (
        <Group>
          <Button onClick={() => setAdding(true)}>
            {data.total === 1
              ? 'Add this cover'
              : `Add these ${data.total.toLocaleString()} covers`}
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
                    <Table.Th>Cover</Table.Th>
                    <Table.Th>Artist</Table.Th>
                    <Table.Th>Title</Table.Th>
                    <Table.Th>Release</Table.Th>
                    <Table.Th>Size</Table.Th>
                    <Table.Th>Reason</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {data.files.map((file) => {
                    const proposal = file.proposal_id;
                    const title = file.title ?? filename(file.relative_path);
                    return (
                      <Table.Tr
                        key={file.file_id}
                        style={{ cursor: 'pointer' }}
                        onClick={() => onOpen(file.file_id)}
                      >
                        <Table.Td>
                          {file.cover ? (
                            <CoverImage
                              sha={file.cover.asset_sha256}
                              alt={`Cover found for ${title}`}
                              size={48}
                            />
                          ) : (
                            '—'
                          )}
                        </Table.Td>
                        <Table.Td>{file.artist ?? '—'}</Table.Td>
                        <Table.Td>
                          {/* A button so the track can be opened from the keyboard. */}
                          <UnstyledButton fz="sm">{title}</UnstyledButton>
                        </Table.Td>
                        <Table.Td>{file.release?.title ?? '—'}</Table.Td>
                        <Table.Td style={{ whiteSpace: 'nowrap' }}>
                          {file.cover ? dimensions(file.cover) : '—'}
                        </Table.Td>
                        <Table.Td>
                          {file.reason_text ?? (proposal ? null : '—')}
                          {proposal && onOpenProposals && (
                            <Button
                              size="compact-xs"
                              variant="light"
                              onClick={(event) => {
                                event.stopPropagation();
                                onOpenProposals(proposal);
                              }}
                            >
                              See the proposal
                            </Button>
                          )}
                        </Table.Td>
                      </Table.Tr>
                    );
                  })}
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
      <AcceptDialog
        kind="cover"
        filter={adding ? { search } : null}
        onClose={() => setAdding(false)}
      />
    </Stack>
  );
}
