import { useState } from 'react';
import {
  Alert, Anchor, Box, Button, Card, Flex, Group, Loader, NativeSelect, Pagination,
  SegmentedControl, SimpleGrid, Stack, Table, Text, TextInput, Title, UnstyledButton,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import {
  api, type LookupRequest, type MetadataState, type MetadataSummary, type ReviewFile, type ReviewFilter,
  type ReviewGroup,
} from '../api';
import { filename } from '../playback/describe';
import { AcceptDialog } from './AcceptDialog';
import { FileControls } from './FileControls';
import { LookupDialog } from './LookupDialog';
import { MetricCard } from './MetricCard';
import {
  asPlayable, GROUP_LABEL, reasonWords, recordingName, STATE_LABEL, STRENGTH_LABEL,
} from './metadataText';
import { ResetFiltersButton } from './ResetFiltersButton';

/** Every track by where it stands, the filters over them and accepting many at once. */

const GROUPS = Object.keys(GROUP_LABEL) as ReviewGroup[];

/** The filters, and the name of a chosen recording to show beside its ID. */
export type MatchFilters = ReviewFilter & { recording?: string };

export const STARTING_FILTERS: MatchFilters = { group: 'not_looked_up' };

export function Matches({
  summary,
  filters,
  onFilters,
  onOpen,
  onOpenProposals,
}: {
  summary: MetadataSummary;
  filters: MatchFilters;
  onFilters: (filters: MatchFilters) => void;
  onOpen: (fileId: string) => void;
  onOpenProposals?: () => void;
}) {
  const [view, setView] = useState('tracks');
  const [page, setPage] = useState(1);
  const [showFilters, setShowFilters] = useState(false);
  const [lookup, setLookup] = useState<LookupRequest | null>(null);
  const [accepting, setAccepting] = useState<ReviewFilter | null>(null);
  const review = useQuery({ queryKey: ['metadata-review-summary'], queryFn: api.reviewSummary });
  const change = (next: MatchFilters) => {
    onFilters(next);
    setPage(1);
  };
  const { group } = filters;
  // Said on the closed button, or a narrowed list on a phone looks like the whole one.
  const narrowing = Object.entries(filters).filter(
    ([key, value]) => value && key !== 'group' && key !== 'recording',
  ).length;

  return (
    <Stack gap="md">
      {review.error && <Alert color="red">{review.error.message}</Alert>}
      {review.data && (
        <SimpleGrid cols={{ base: 2, sm: 3, lg: 5 }} spacing="md">
          {GROUPS.map((key) => (
            <MetricCard
              key={key}
              metric={{
                key,
                label: GROUP_LABEL[key],
                state: 'ok',
                count: review.data.counts[key],
                detail: null,
                filter: key,
              }}
              onOpen={() => {
                setView('tracks');
                change({ group: key });
              }}
            />
          ))}
        </SimpleGrid>
      )}
      {review.data?.behind && (
        <Group gap="xs">
          <Text size="sm">Simulate to update these.</Text>
          {onOpenProposals && (
            <Button size="compact-sm" variant="light" onClick={onOpenProposals}>
              Go to Proposals
            </Button>
          )}
        </Group>
      )}
      <SegmentedControl
        aria-label="View"
        value={view}
        onChange={(value) => {
          setView(value);
          setPage(1);
        }}
        data={[
          { value: 'tracks', label: 'By track' },
          { value: 'recordings', label: 'By recording' },
        ]}
        style={{ alignSelf: 'flex-start' }}
      />
      {view === 'recordings' ? (
        <Recordings
          page={page}
          onPage={setPage}
          onPick={(recording_id, recording) => {
            setView('tracks');
            change({ recording_id, recording });
          }}
        />
      ) : (
        <Flex direction={{ base: 'column', md: 'row' }} gap="md" align={{ md: 'flex-start' }}>
          <Box hiddenFrom="md">
            <Button variant="default" onClick={() => setShowFilters(!showFilters)}>
              {showFilters ? 'Hide filters' : narrowing ? `Filters (${narrowing})` : 'Filters'}
            </Button>
          </Box>
          <Box w={{ base: '100%', md: 220 }} display={{ base: showFilters ? 'block' : 'none', md: 'block' }}>
            <Filters filters={filters} onChange={change} />
          </Box>
          <Stack gap="sm" style={{ flex: 1, minWidth: 0 }} w="100%">
            <Title order={3}>{group ? GROUP_LABEL[group] : 'All tracks'}</Title>
            {filters.recording_id && (
              <Group gap="xs">
                <Text size="sm">Recording: {filters.recording}</Text>
                <Button
                  size="compact-xs"
                  variant="default"
                  onClick={() => change({ ...filters, recording_id: undefined })}
                >
                  All recordings
                </Button>
              </Group>
            )}
            {(filters.state || filters.sound) && (
              <Group gap="xs">
                <Text size="sm">
                  Showing only:{' '}
                  {filters.sound
                    ? 'not yet identified by sound'
                    : (STATE_LABEL[filters.state as MetadataState] ?? filters.state).toLowerCase()}
                </Text>
                <Button
                  size="compact-xs"
                  variant="default"
                  onClick={() => change({ ...filters, state: undefined, sound: undefined })}
                >
                  All tracks
                </Button>
              </Group>
            )}
            {(group === 'not_looked_up'
              || filters.state === 'not_looked_up'
              || filters.state === 'out_of_date')
              && summary.provider.enabled && (
              <LookUp summary={summary} onLookUp={setLookup} />
            )}
            {group === 'changes_to_approve' && onOpenProposals && (
              <Group>
                <Button variant="light" onClick={onOpenProposals}>
                  Approve in Proposals
                </Button>
              </Group>
            )}
            <Tracks
              filters={filters}
              page={page}
              onPage={setPage}
              onOpen={onOpen}
              onAccept={setAccepting}
            />
          </Stack>
        </Flex>
      )}
      <LookupDialog request={lookup} onClose={() => setLookup(null)} />
      <AcceptDialog filter={accepting} onClose={() => setAccepting(null)} />
    </Stack>
  );
}

function LookUp({
  summary,
  onLookUp,
}: {
  summary: MetadataSummary;
  onLookUp: (request: LookupRequest) => void;
}) {
  const offered = (['not_looked_up', 'out_of_date'] as const).filter(
    (state) => summary.counts[state] > 0,
  );
  if (offered.length === 0) return null;
  return (
    <Group gap="xs">
      {offered.map((state) => {
        const count = summary.counts[state];
        const tracks = count === 1 ? 'track' : 'tracks';
        return (
          <Button
            key={state}
            disabled={summary.lookup !== null}
            onClick={() => onLookUp({ scope: 'state', state })}
          >
            Look up {count.toLocaleString()} {state === 'out_of_date' ? 'out-of-date ' : ''}
            {tracks}
          </Button>
        );
      })}
      {summary.lookup && (
        <Text size="sm" c="dimmed">
          A lookup is already running
        </Text>
      )}
    </Group>
  );
}

const SOURCES = {
  recording_id: 'MusicBrainz ID',
  isrc: 'ISRC',
  search: 'Search',
  sound: 'How it sounds',
  manual: 'Your search',
};

const DIFFERENCES = {
  different: 'different',
  spelling: 'only spelling differs',
  same: 'the same',
  blank: 'missing in the file',
};

const PROBLEMS = {
  missing: 'No artist or title',
  placeholder: 'Stand-in values',
  malformed: 'Damaged values',
  conflicting: 'Disagrees with file name or copy',
  spelled: 'Spelled another way',
  credit: 'Featured artist unclear',
};

const choices = (labels: Record<string, string>) => [
  { value: '', label: 'Any' },
  ...Object.entries(labels).map(([value, label]) => ({ value, label })),
];

/** A select's value back as the key it came from; "Any" is no filter. */
const chosen = <T extends string>(labels: Record<T, string>, value: string) =>
  (Object.keys(labels) as T[]).find((key) => key === value);

function Filters({
  filters,
  onChange,
}: {
  filters: MatchFilters;
  onChange: (filters: MatchFilters) => void;
}) {
  const rules = useQuery({ queryKey: ['metadata-rules'], queryFn: api.rules }).data?.rules ?? [];
  const set = (part: MatchFilters) => onChange({ ...filters, ...part });
  // One control for both halves: neither means anything without the other.
  const differences = (['artist', 'title'] as const).flatMap((field) =>
    Object.entries(DIFFERENCES).map(([compared, words]) => ({
      value: `${field}:${compared}`,
      label: `${field === 'artist' ? 'Artist' : 'Title'} ${words}`,
    })),
  );

  return (
    <Stack gap="xs">
      <TextInput
        label="Search"
        placeholder="artist, title, album or path"
        value={filters.search ?? ''}
        onChange={(event) => set({ search: event.currentTarget.value })}
      />
      <NativeSelect
        label="Group"
        value={filters.group ?? ''}
        onChange={(event) => set({ group: chosen(GROUP_LABEL, event.currentTarget.value) })}
        data={choices(GROUP_LABEL)}
      />
      <NativeSelect
        label="Strength"
        value={filters.strength ?? ''}
        onChange={(event) => set({ strength: chosen(STRENGTH_LABEL, event.currentTarget.value) })}
        data={choices(STRENGTH_LABEL)}
      />
      <NativeSelect
        label="Found by"
        value={filters.source ?? ''}
        onChange={(event) => set({ source: chosen(SOURCES, event.currentTarget.value) })}
        data={choices(SOURCES)}
      />
      <NativeSelect
        label="Compared with your file"
        value={filters.field ? `${filters.field}:${filters.compared}` : ''}
        onChange={(event) => {
          const [field, compared = ''] = event.currentTarget.value.split(':');
          set({
            field: field === 'artist' || field === 'title' ? field : undefined,
            compared: chosen(DIFFERENCES, compared),
          });
        }}
        data={[{ value: '', label: 'Any' }, ...differences]}
      />
      <NativeSelect
        label="Problem"
        value={filters.problem ?? ''}
        onChange={(event) => set({ problem: chosen(PROBLEMS, event.currentTarget.value) })}
        data={choices(PROBLEMS)}
      />
      <TextInput
        label="Folder"
        placeholder="House"
        value={filters.folder ?? ''}
        onChange={(event) => set({ folder: event.currentTarget.value })}
      />
      <NativeSelect
        label="Accepted by"
        value={filters.accepted_by ?? ''}
        onChange={(event) => set({ accepted_by: event.currentTarget.value || undefined })}
        data={[
          { value: '', label: 'Any' },
          { value: 'owner', label: 'You' },
          ...rules.map((rule) => ({ value: rule.rule_key, label: `Rule: ${rule.name}` })),
        ]}
      />
      <ResetFiltersButton
        filtered={Object.values(filters).some(Boolean)}
        onReset={() => onChange({})}
      />
    </Stack>
  );
}

function Tracks({
  filters,
  page,
  onPage,
  onOpen,
  onAccept,
}: {
  filters: MatchFilters;
  page: number;
  onPage: (page: number) => void;
  onOpen: (fileId: string) => void;
  onAccept: (filter: ReviewFilter) => void;
}) {
  const { recording: _name, ...filter } = filters;
  const asked = { ...filter, page, page_size: 50 };
  const { data, error, isPending, isPlaceholderData } = useQuery({
    queryKey: ['metadata-review-files', asked],
    queryFn: () => api.reviewFiles(asked),
    placeholderData: (previous) => previous,
  });
  if (data && !isPlaceholderData && page > Math.max(1, data.pages)) onPage(Math.max(1, data.pages));

  if (error) {
    return (
      <Alert color="red" title="Could not load the tracks">
        {error.message}
      </Alert>
    );
  }
  if (isPending) return <Loader />;
  return (
    <>
      {data.acceptable > 0 && !isPlaceholderData && (
        <Stack gap={4} align="flex-start">
          <Button onClick={() => onAccept(filter)}>
            {data.acceptable === 1
              ? 'Accept this match'
              : `Accept these ${data.acceptable.toLocaleString()} matches`}
          </Button>
          <Text size="xs" c="dimmed">
            Ambiguous tracks are never included.
          </Text>
        </Stack>
      )}
      <Text size="sm" c="dimmed">
        {data.total.toLocaleString()} {data.total === 1 ? 'track' : 'tracks'}
      </Text>
      <Card withBorder radius="md" padding={0}>
        <Table highlightOnHover style={{ overflowWrap: 'anywhere' }}>
          <Table.Tbody>
            {data.files.map((file) => (
              <Row key={file.file_id} file={file} onOpen={onOpen} />
            ))}
          </Table.Tbody>
        </Table>
        {data.files.length === 0 && (
          <Text p="lg" c="dimmed" ta="center" size="sm">
            No tracks here.
          </Text>
        )}
      </Card>
      <Pages page={page} pages={data.pages} onPage={onPage} />
    </>
  );
}

function Row({ file, onOpen }: { file: ReviewFile; onOpen: (fileId: string) => void }) {
  const why = file.strength ? STRENGTH_LABEL[file.strength] : reasonWords(file.state, file.reason);
  const by = file.accepted_by;
  return (
    <Table.Tr style={{ cursor: 'pointer' }} onClick={() => onOpen(file.file_id)}>
      <Table.Td w={90} style={{ verticalAlign: 'top' }}>
        <FileControls file={asPlayable(file)} />
      </Table.Td>
      <Table.Td>
        {/* A button so the track can be opened from the keyboard. */}
        <UnstyledButton fz="sm" fw={600}>
          {file.artist ?? '—'} - {file.title ?? filename(file.relative_path)}
        </UnstyledButton>
        {file.best && <Text size="sm">Matched: {recordingName(file.best)}</Text>}
        {why && (
          <Text size="xs" c="dimmed">
            {why}
          </Text>
        )}
        {by && (
          <Text size="xs" c="dimmed">
            Accepted by {by.kind === 'rule' ? `your rule ${by.name}` : 'you'}
          </Text>
        )}
      </Table.Td>
    </Table.Tr>
  );
}

function Recordings({
  page,
  onPage,
  onPick,
}: {
  page: number;
  onPage: (page: number) => void;
  onPick: (recordingId: string, name: string) => void;
}) {
  const [search, setSearch] = useState('');
  const asked = { search, page };
  const { data, error } = useQuery({
    queryKey: ['metadata-review-recordings', asked],
    queryFn: () => api.reviewRecordings(asked),
    placeholderData: (previous) => previous,
  });

  return (
    <Stack gap="sm">
      <TextInput
        label="Search recordings"
        value={search}
        onChange={(event) => {
          setSearch(event.currentTarget.value);
          onPage(1);
        }}
        maw={320}
      />
      {error && <Alert color="red">{error.message}</Alert>}
      {!data && !error && <Loader />}
      {data?.total === 0 && (
        <Text size="sm">No recording is matched to more than one track.</Text>
      )}
      {data?.recordings.map((row) => (
        <Card key={row.recording_id} withBorder radius="md" padding="sm">
          <Group justify="space-between" gap="xs">
            <Anchor
              component="button"
              type="button"
              size="sm"
              ta="left"
              style={{ overflowWrap: 'anywhere' }}
              onClick={() => onPick(row.recording_id, recordingName(row))}
            >
              {recordingName(row)}
            </Anchor>
            <Text size="sm" c="dimmed">
              {row.tracks.toLocaleString()} tracks
            </Text>
          </Group>
        </Card>
      ))}
      {data && <Pages page={page} pages={data.pages} onPage={onPage} />}
    </Stack>
  );
}

function Pages({
  page,
  pages,
  onPage,
}: {
  page: number;
  pages: number;
  onPage: (page: number) => void;
}) {
  if (pages <= 1) return null;
  return (
    <Group justify="center">
      <Pagination
        value={page}
        onChange={onPage}
        total={pages}
        siblings={1}
        getControlProps={(control) => ({ 'aria-label': control })}
      />
    </Group>
  );
}
