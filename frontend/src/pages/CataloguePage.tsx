import { useState } from 'react';
import {
  Alert, Badge, Button, Card, Group, Loader, Pagination, SegmentedControl, Select, Stack,
  Table, Text, TextInput, Title, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api, type BrowseGroup, type CatalogueFile } from '../api';
import { FileDetailDrawer } from '../components/FileDetailDrawer';

/**
 * The catalogue workspace.
 *
 * Pagination, filtering and sorting are all server-side: a 50,000-file library
 * must never be loaded into the browser (PRD §2).
 *
 * Selection is frozen server-side before any bulk action, so the count shown
 * is the count that would be acted on — not a filter that might match
 * something different by the time it runs.
 */

const ISSUE_OPTIONS = [
  { value: '', label: 'All files' },
  { value: 'missing_artist', label: 'Missing artist' },
  { value: 'missing_title', label: 'Missing title' },
  { value: 'missing_album', label: 'Missing album' },
  { value: 'no_tags', label: 'No tags at all' },
  { value: 'unreadable', label: 'Unreadable or malformed' },
  { value: 'no_bitrate', label: 'No bitrate recorded' },
  { value: 'low_bitrate', label: 'Below 192 kbps' },
  // Not an issue, but the destination the Overview's unsupported tile opens,
  // and the only way to see what the traversal inventoried but did not analyse.
  { value: 'unsupported', label: 'Unsupported files' },
];

const SORT_OPTIONS = [
  { value: 'path', label: 'Path' },
  { value: 'artist', label: 'Artist' },
  { value: 'title', label: 'Title' },
  { value: 'album', label: 'Album' },
  { value: 'size', label: 'Size' },
  { value: 'duration', label: 'Duration' },
  { value: 'bitrate', label: 'Bitrate' },
  { value: 'added', label: 'First seen' },
];

function duration(seconds: number | null): string {
  if (seconds === null) return '—';
  const total = Math.round(seconds);
  return `${String(Math.floor(total / 60))}:${String(total % 60).padStart(2, '0')}`;
}

function bitrate(bps: number | null): string {
  return bps === null ? '—' : `${String(Math.round(bps / 1000))}k`;
}

function size(bytes: number | null): string {
  if (bytes === null) return '—';
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

/**
 * Artist and album browsing lives here rather than in the sidebar (CAT-09).
 *
 * Two reasons. PRD §8.2 fixes the navigation at Overview, Catalogue, Jobs and
 * Settings for this release, and CAT-09 explicitly rules out an album-first
 * workflow — so these are additional ways into the same file list, not a
 * parallel hierarchy competing with it. Drilling in switches to Files with the
 * group applied, which is why the count on a row and the count it opens agree:
 * they are the same predicate.
 */
const VIEWS = [
  { value: 'files', label: 'Files' },
  { value: 'artist', label: 'Artists' },
  { value: 'album', label: 'Albums' },
];

export function CataloguePage({ initialIssue = '' }: { initialIssue?: string }) {
  const [view, setView] = useState('files');
  const [search, setSearch] = useState('');
  const [issue, setIssue] = useState(initialIssue);
  const [artist, setArtist] = useState<BrowseGroup | null>(null);
  const [album, setAlbum] = useState<BrowseGroup | null>(null);
  const [sort, setSort] = useState('path');
  const [direction, setDirection] = useState<'asc' | 'desc'>('asc');
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<string | null>(null);

  const group = artist ?? album;
  const groupFilter = artist
    ? { artist: artist.value ?? '' }
    : album
      ? { album: album.value ?? '' }
      : {};
  const filter = { search, issue, sort, direction, page, page_size: 50, ...groupFilter };

  const { data, isPending, isFetching, error } = useQuery({
    queryKey: ['files', filter],
    queryFn: () => api.files(filter),
    enabled: view === 'files',
  });

  const browse = useQuery({
    queryKey: ['browse', view, search, page],
    queryFn: () => api.browse(view, { search, page, page_size: 50 }),
    enabled: view !== 'files',
  });

  const selection = useMutation({
    mutationFn: () => api.selection({ search, issue, ...groupFilter }),
  });

  const drillInto = (by: string, chosen: BrowseGroup) => {
    if (by === 'artist') {
      setArtist(chosen);
      setAlbum(null);
    } else {
      setAlbum(chosen);
      setArtist(null);
    }
    setPage(1);
    setView('files');
  };

  const failure = error ?? browse.error;

  const clearGroup = () => {
    setArtist(null);
    setAlbum(null);
    setPage(1);
  };

  return (
    <Stack gap="md">
      <Group justify="space-between" align="flex-start">
        <Title order={2}>Catalogue</Title>
        {(isFetching || browse.isFetching) && <Loader size="xs" aria-label="Loading" />}
      </Group>

      <SegmentedControl
        data={VIEWS}
        value={view}
        onChange={(value) => {
          setView(value);
          setPage(1);
        }}
        w="fit-content"
      />

      {group && (
        <Group gap="xs">
          <Text size="sm" c="dimmed">
            Showing {artist ? 'artist' : 'album'}
          </Text>
          <Badge
            variant="light"
            rightSection={
              <UnstyledButton onClick={clearGroup} aria-label="Clear">
                <Text size="xs">×</Text>
              </UnstyledButton>
            }
          >
            {group.label}
          </Badge>
        </Group>
      )}

      <Card withBorder radius="md" padding="sm">
        <Group gap="sm" align="flex-end" wrap="wrap">
          <TextInput
            label="Search"
            placeholder="artist, title, album or path"
            value={search}
            onChange={(event) => {
              setSearch(event.currentTarget.value);
              setPage(1);
            }}
            w={260}
          />
          <Select
            label="Filter"
            disabled={view !== 'files'}
            data={ISSUE_OPTIONS}
            value={issue}
            onChange={(value) => {
              setIssue(value ?? '');
              setPage(1);
            }}
            w={200}
            allowDeselect={false}
          />
          <Select
            label="Sort by"
            disabled={view !== 'files'}
            data={SORT_OPTIONS}
            value={sort}
            onChange={(value) => setSort(value ?? 'path')}
            w={150}
            allowDeselect={false}
          />
          <Button
            variant="default"
            disabled={view !== 'files'}
            onClick={() => setDirection(direction === 'asc' ? 'desc' : 'asc')}
            aria-label={`Sort ${direction === 'asc' ? 'descending' : 'ascending'}`}
          >
            {direction === 'asc' ? 'Ascending' : 'Descending'}
          </Button>
          <Button
            variant="light"
            onClick={() => selection.mutate()}
            loading={selection.isPending}
            disabled={view !== 'files' || !data?.total}
          >
            Select all matching
          </Button>
        </Group>

        {selection.data && (
          <Alert mt="sm" color="indigo" variant="light" title="Selection frozen">
            <Text size="sm">
              {selection.data.count.toLocaleString()} file
              {selection.data.count === 1 ? '' : 's'} selected across all pages.
              {selection.data.truncated && ' Truncated at the maximum selection size.'}
            </Text>
            <Text size="xs" c="dimmed" mt={4}>
              This is a fixed list of file ids, not a filter re-run later. Bulk operations arrive
              in release 0.4; this proves the selection is exact.
            </Text>
          </Alert>
        )}
      </Card>

      {failure && (
        <Alert color="red" variant="light" title="Could not load the catalogue">
          {failure instanceof Error ? failure.message : 'Unknown error'}
        </Alert>
      )}

      {view !== 'files' && browse.data && (
        <>
          <Text size="sm" c="dimmed">
            {browse.data.total.toLocaleString()} {view}
            {browse.data.total === 1 ? '' : 's'} across the audio in the catalogue
          </Text>
          <Card withBorder radius="md" padding={0}>
            <Table highlightOnHover stickyHeader>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>{view === 'artist' ? 'Artist' : 'Album'}</Table.Th>
                  <Table.Th w={120}>Files</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {browse.data.groups.map((entry) => (
                  <Table.Tr
                    key={entry.value ?? '(none)'}
                    style={{ cursor: 'pointer' }}
                    onClick={() => drillInto(view, entry)}
                  >
                    <Table.Td>
                      <Text size="sm" lineClamp={1} c={entry.value ? undefined : 'dimmed'}>
                        {entry.value ? entry.label : `No ${view} tag`}
                      </Text>
                    </Table.Td>
                    <Table.Td>
                      <Text size="sm" ff="monospace">
                        {entry.files.toLocaleString()}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            {browse.data.groups.length === 0 && (
              <Text p="lg" c="dimmed" ta="center" size="sm">
                Nothing to browse yet. Start a scan from the Overview.
              </Text>
            )}
          </Card>
          {browse.data.pages > 1 && (
            <Group justify="center">
              <Pagination value={page} onChange={setPage} total={browse.data.pages} siblings={1} />
            </Group>
          )}
        </>
      )}

      {view !== 'files' ? null : isPending ? (
        <Loader />
      ) : data ? (
        <>
          <Group justify="space-between">
            <Text size="sm" c="dimmed">
              {data.total.toLocaleString()} file{data.total === 1 ? '' : 's'}
              {issue ? ` matching “${ISSUE_OPTIONS.find((o) => o.value === issue)?.label ?? issue}”` : ''}
              {group ? ` in “${group.label}”` : ''}
            </Text>
          </Group>

          <Card withBorder radius="md" padding={0}>
            <Table highlightOnHover stickyHeader>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Artist</Table.Th>
                  <Table.Th>Title</Table.Th>
                  <Table.Th>Album</Table.Th>
                  <Table.Th w={70}>Time</Table.Th>
                  <Table.Th w={70}>Rate</Table.Th>
                  <Table.Th w={90}>Size</Table.Th>
                  <Table.Th w={110}>State</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {data.files.map((file) => (
                  <Row key={file.id} file={file} onOpen={() => setSelected(file.id)} />
                ))}
              </Table.Tbody>
            </Table>
            {data.files.length === 0 && (
              <Text p="lg" c="dimmed" ta="center" size="sm">
                No files match. If nothing has been scanned yet, start a scan from the Overview.
              </Text>
            )}
          </Card>

          {data.pages > 1 && (
            <Group justify="center">
              <Pagination value={page} onChange={setPage} total={data.pages} siblings={1} />
            </Group>
          )}
        </>
      ) : null}

      <FileDetailDrawer fileId={selected} onClose={() => setSelected(null)} />
    </Stack>
  );
}

function Row({ file, onOpen }: { file: CatalogueFile; onOpen: () => void }) {
  const broken = file.parse_status !== null && file.parse_status !== 'ok';
  return (
    <Table.Tr style={{ cursor: 'pointer' }} onClick={onOpen}>
      <Table.Td>
        <Text size="sm" lineClamp={1}>
          {file.artist ?? <Text span c="dimmed">—</Text>}
        </Text>
      </Table.Td>
      <Table.Td>
        <Text size="sm" lineClamp={1}>
          {file.title ?? <Text span c="dimmed" ff="monospace" fz="xs">{file.path}</Text>}
        </Text>
      </Table.Td>
      <Table.Td>
        <Text size="sm" lineClamp={1} c={file.album ? undefined : 'dimmed'}>
          {file.album ?? '—'}
        </Text>
      </Table.Td>
      <Table.Td>
        <Text size="sm" c="dimmed">{duration(file.duration_seconds)}</Text>
      </Table.Td>
      <Table.Td>
        <Text size="sm" c="dimmed">{bitrate(file.bitrate_bps)}</Text>
      </Table.Td>
      <Table.Td>
        <Text size="sm" c="dimmed">{size(file.size_bytes)}</Text>
      </Table.Td>
      <Table.Td>
        {broken ? (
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
        )}
      </Table.Td>
    </Table.Tr>
  );
}
