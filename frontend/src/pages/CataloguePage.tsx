import { FileControls } from '../components/FileControls';
import { useState } from 'react';
import {
  Alert, Badge, Button, Card, Group, Loader, Pagination, SegmentedControl, Select, Stack,
  Table, Text, TextInput, Title, Tooltip, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api, type BrowseGroup, type CatalogueFile } from '../api';
import { FileDetailDrawer } from '../components/FileDetailDrawer';
import { ResetFiltersButton } from '../components/ResetFiltersButton';
import { SortableHeader, useTableSort } from '../components/SortableHeader';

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
  { value: 'no_artwork', label: 'No embedded artwork' },
  { value: 'unreadable', label: 'Unreadable or malformed' },
  { value: 'no_bitrate', label: 'No bitrate recorded' },
  // Says MP3 because the threshold is an MP3 threshold. Applying 192 kbps to
  // FLAC would be meaningless and to ALAC actively wrong, whose declared
  // bitrate is the decoded PCM rate.
  { value: 'low_bitrate', label: 'MP3 below 192 kbps' },
  // Not issues, but the destinations the Overview's composition tiles open,
  // and the only way to see what the traversal inventoried but did not parse.
  { value: 'awaiting_analysis', label: 'Awaiting analysis' },
  { value: 'unsupported_audio', label: 'Unsupported audio' },
  { value: 'ancillary', label: 'Ancillary files' },
  { value: 'other_files', label: 'Other files' },
  { value: 'unsupported', label: 'All not analysed' },
];

/** Containers the catalogue can filter on. Allowlisted server-side too. */
const FORMAT_OPTIONS = [
  { value: '', label: 'Any format' },
  { value: 'mp3', label: 'MP3' },
  { value: 'flac', label: 'FLAC' },
  { value: 'mp4', label: 'M4A' },
];

/** Codec rather than container, because M4A is two different things. */
const CODEC_OPTIONS = [
  { value: '', label: 'Any codec' },
  { value: 'mp3', label: 'MP3' },
  { value: 'flac', label: 'FLAC (lossless)' },
  { value: 'aac', label: 'AAC (lossy)' },
  { value: 'alac', label: 'ALAC (lossless)' },
];

/** Short label for the format column: container, narrowed by codec where the
 * container alone does not say enough. "M4A" tells you nothing about quality. */
function formatLabel(file: CatalogueFile): string {
  if (file.container === null) return '—';
  if (file.container === 'mp4') return file.audio_codec === 'alac' ? 'M4A·ALAC' : 'M4A·AAC';
  return file.container.toUpperCase();
}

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

/** Why a bitrate may not mean what it looks like. Shown on hover rather than
 * inline, so the number stays readable and the caveat stays available. */
function bitrateNote(file: CatalogueFile): string | null {
  if (file.bitrate_bps === null) return null;
  if (file.bitrate_source === 'container_header' && file.lossless) {
    return 'Declared by the container. For ALAC this is the decoded PCM rate, not what the file stores.';
  }
  if (file.lossless) return 'Lossless. Not comparable with a lossy bitrate.';
  return null;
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
  const [format, setFormat] = useState('');
  const [codec, setCodec] = useState('');
  const [page, setPage] = useState(1);
  const sorting = useTableSort({ initial: 'path', onSortChange: () => setPage(1) });
  const { sort, descending } = sorting;
  const [selected, setSelected] = useState<string | null>(null);

  const group = artist ?? album;
  const groupFilter = artist
    ? { artist: artist.value ?? '' }
    : album
      ? { album: album.value ?? '' }
      : {};
  // The files endpoint takes 'asc'/'desc'; mapped here, at the query boundary.
  const direction: 'asc' | 'desc' = descending ? 'desc' : 'asc';
  const filter = { search, issue, format, codec, sort, direction, page, page_size: 50, ...groupFilter };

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
    mutationFn: () => api.selection({ search, issue, format, codec, ...groupFilter }),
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

  const filtered = !!(search || issue || format || codec || group);
  // Filters only. Sorting, the view and the frozen selection are deliberately left alone.
  const resetFilters = () => {
    setSearch('');
    setIssue('');
    setFormat('');
    setCodec('');
    setArtist(null);
    setAlbum(null);
    setPage(1);
  };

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
            label="Format"
            disabled={view !== 'files'}
            data={FORMAT_OPTIONS}
            value={format}
            onChange={(value) => {
              setFormat(value ?? '');
              setPage(1);
            }}
            w={140}
            allowDeselect={false}
          />
          <Select
            label="Codec"
            disabled={view !== 'files'}
            data={CODEC_OPTIONS}
            value={codec}
            onChange={(value) => {
              setCodec(value ?? '');
              setPage(1);
            }}
            w={170}
            allowDeselect={false}
          />
          <ResetFiltersButton filtered={filtered} onReset={resetFilters} />
          <Select
            label="Sort by"
            disabled={view !== 'files'}
            data={SORT_OPTIONS}
            value={sort}
            onChange={(value) => sorting.sortBy(value ?? 'path')}
            w={150}
            allowDeselect={false}
          />
          <Button
            variant="default"
            disabled={view !== 'files'}
            onClick={sorting.toggleDirection}
            aria-label={`Sort ${descending ? 'ascending' : 'descending'}`}
          >
            {descending ? 'Descending' : 'Ascending'}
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
                  <SortableHeader label="Artist" column="artist" sorting={sorting} />
                  <SortableHeader label="Title" column="title" sorting={sorting} />
                  <SortableHeader label="Album" column="album" sorting={sorting} />
                  <SortableHeader label="Format" w={95} sorting={sorting} />
                  <SortableHeader label="Time" column="duration" w={70} sorting={sorting} />
                  <SortableHeader label="Rate" column="bitrate" w={70} sorting={sorting} />
                  <SortableHeader label="Size" column="size" w={90} sorting={sorting} />
                  <SortableHeader label="State" w={110} sorting={sorting} />
                  <SortableHeader label="Playback" w={90} sorting={sorting} />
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
  const note = bitrateNote(file);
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
        <Group gap={4} wrap="nowrap">
          <Text size="xs" ff="monospace" c={file.container ? undefined : 'dimmed'}>
            {formatLabel(file)}
          </Text>
          {file.lossless === true && file.container !== 'flac' && (
            <Badge color="violet" variant="light" size="xs">
              lossless
            </Badge>
          )}
        </Group>
      </Table.Td>
      <Table.Td>
        <Text size="sm" c="dimmed">{duration(file.duration_seconds)}</Text>
      </Table.Td>
      <Table.Td>
        {note ? (
          <Tooltip label={note} multiline w={260} withArrow>
            <Text size="sm" c="dimmed" style={{ textDecoration: 'underline dotted' }}>
              {bitrate(file.bitrate_bps)}
            </Text>
          </Tooltip>
        ) : (
          <Text size="sm" c="dimmed">{bitrate(file.bitrate_bps)}</Text>
        )}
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
      <Table.Td>
        <FileControls file={file} />
      </Table.Td>
    </Table.Tr>
  );
}
