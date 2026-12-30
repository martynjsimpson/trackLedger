import { useState } from 'react';
import {
  Alert, Button, Card, Group, Loader, Pagination, SimpleGrid, Stack, Table, Text, TextInput,
  Title, UnstyledButton,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import {
  api, type AlbumState, type LookupRequest, type MetadataSummary, type RuleRef,
} from '../api';
import { filename } from '../playback/describe';
import { AcceptDialog } from './AcceptDialog';
import { LookupDialog } from './LookupDialog';
import { MetricCard } from './MetricCard';
import { ALBUM_STATE_LABEL, releaseName } from './metadataText';

/** Albums for accepted tracks: the counts, one state's tracks and the bulk steps. */

const STATES = Object.keys(ALBUM_STATE_LABEL) as AlbumState[];

interface Opening {
  onOpen: (fileId: string) => void;
  onOpenProposals?: (proposalId: string) => void;
}

export function Albums({
  summary,
  rule,
  onClearRule,
  initialState = '',
  ...opening
}: {
  /** The list another page asked for. */
  initialState?: string;
  summary: MetadataSummary;
  /** Only the albums this rule chose. */
  rule: RuleRef | null;
  onClearRule: () => void;
} & Opening) {
  const counts = useQuery({ queryKey: ['album-summary'], queryFn: api.albumSummary });
  const [state, setState] = useState<AlbumState>(
    rule ? 'chosen' : (STATES.find((key) => key === initialState) ?? 'to_find'),
  );
  const data = counts.data;

  if (counts.error) {
    return (
      <Alert color="red" title="Could not load the albums">
        {counts.error.message}
      </Alert>
    );
  }
  if (!data) return <Loader />;
  if (STATES.every((key) => data.counts[key] === 0)) {
    return (
      <Text size="sm">Accept matches first. An album is found from the recording you accepted.</Text>
    );
  }

  return (
    <Stack gap="md">
      <SimpleGrid cols={{ base: 2, sm: 5 }} spacing="md">
        {STATES.map((key) => (
          <MetricCard
            key={key}
            metric={{
              key,
              label: ALBUM_STATE_LABEL[key],
              state: 'ok',
              count: data.counts[key],
              detail: null,
              filter: key,
            }}
            onOpen={() => {
              onClearRule();
              setState(key);
            }}
          />
        ))}
      </SimpleGrid>
      {rule && (
        <Group gap="xs">
          <Text size="sm">Chosen by your rule {rule.name}</Text>
          <Button size="compact-xs" variant="default" onClick={onClearRule}>
            All albums
          </Button>
        </Group>
      )}
      <AlbumTracks
        key={`${state} ${rule?.rule_key ?? ''}`}
        ruleKey={rule?.rule_key}
        state={state}
        count={data.counts[state]}
        summary={summary}
        {...opening}
      />
    </Stack>
  );
}

function AlbumTracks({
  state,
  count,
  summary,
  ruleKey,
  onOpen,
  onOpenProposals,
}: {
  state: AlbumState;
  count: number;
  summary: MetadataSummary;
  ruleKey?: string;
} & Opening) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const [lookup, setLookup] = useState<LookupRequest | null>(null);
  const [accepting, setAccepting] = useState(false);
  const filter = { state, search, page, page_size: 50, accepted_by: ruleKey };
  const { data, error, isPending } = useQuery({
    queryKey: ['albums', filter],
    queryFn: () => api.albums(filter),
    placeholderData: (previous) => previous,
  });
  if (data && page > Math.max(1, data.pages)) setPage(Math.max(1, data.pages));
  const findable = state === 'to_find' || state === 'out_of_date' || state === 'unresolved';
  const tracks = `${count.toLocaleString()} ${count === 1 ? 'track' : 'tracks'}`;

  return (
    <Stack gap="sm">
      <Title order={3}>{ALBUM_STATE_LABEL[state]}</Title>
      {findable && summary.provider.enabled && count > 0 && (
        <Group gap="xs">
          <Button
            disabled={summary.lookup !== null}
            onClick={() => setLookup({ scope: 'state', state, question: 'album' })}
          >
            {state === 'unresolved' ? `Search again for ${tracks}` : `Find albums for ${tracks}`}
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
      {/* A rule's own albums can be accepted too, to keep them once it is revoked. */}
      {(state === 'clear' || ruleKey) && data && data.total > 0 && (
        <Group>
          <Button onClick={() => setAccepting(true)}>
            {data.total === 1
              ? 'Accept this album'
              : `Accept these ${data.total.toLocaleString()} albums`}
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
                    <Table.Th>Artist</Table.Th>
                    <Table.Th>Title</Table.Th>
                    <Table.Th>Album in file</Table.Th>
                    <Table.Th>Suggested</Table.Th>
                    <Table.Th>Reason</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {data.files.map((file) => {
                    const proposal = file.proposal_id;
                    return (
                      <Table.Tr
                        key={file.file_id}
                        style={{ cursor: 'pointer' }}
                        onClick={() => onOpen(file.file_id)}
                      >
                        <Table.Td>{file.artist ?? '—'}</Table.Td>
                        <Table.Td>
                          {/* A button so the track can be opened from the keyboard. */}
                          <UnstyledButton fz="sm">
                            {file.title ?? filename(file.relative_path)}
                          </UnstyledButton>
                        </Table.Td>
                        <Table.Td>{file.album ?? '—'}</Table.Td>
                        <Table.Td>
                          {file.suggestion ? releaseName(file.suggestion) : '—'}
                        </Table.Td>
                        <Table.Td>
                          {proposal && onOpenProposals ? (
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
                          ) : (
                            (file.reason_text ?? '—')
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
        kind="album"
        filter={accepting ? { search, accepted_by: ruleKey } : null}
        onClose={() => setAccepting(false)}
      />
    </Stack>
  );
}
