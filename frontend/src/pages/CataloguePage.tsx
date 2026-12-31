import { useState } from 'react';
import {
  Alert, Badge, Button, Card, Group, Loader, NativeSelect, Pagination, SegmentedControl, Select,
  Stack, Table, Text, TextInput, Title, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  api, type BrowseGroup, type CatalogueFile, type CatalogueFilter, type CatalogueView,
  type ListedFile, type LookupRequest,
} from '../api';
import { FileDetailDrawer } from '../components/FileDetailDrawer';
import { ProjectedNotice, VIEW_LABEL } from '../components/projection';
import { fieldLabel } from '../components/proposalText';
import { ResetFiltersButton } from '../components/ResetFiltersButton';
import { SortableHeader, useTableSort } from '../components/SortableHeader';
import { ColumnPicker } from '../components/ColumnPicker';
import { LookupDialog } from '../components/LookupDialog';
import { useMetadataSummary } from '../components/metadataText';
import { SIGN_FILTER_OPTIONS, signFilterLabel } from '../components/qualityText';
import { COLUMNS, MINIMUM_COLUMN, SORT_OPTIONS, type CatalogueColumnId } from '../catalogueColumns';
import { useCatalogueColumns } from '../preferences';
import { PageIntro } from '../components/PageIntro';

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
  { value: 'missing_bpm_key', label: 'Missing BPM or key' },
  { value: 'no_tags', label: 'No tags at all' },
  { value: 'no_artwork', label: 'No embedded artwork' },
  { value: 'unreadable', label: 'Unreadable or malformed' },
  { value: 'no_bitrate', label: 'No bitrate recorded' },
  { value: 'not_compared', label: 'Not yet checked for duplicates' },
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

// Without a scroll container the Card clips the columns that do not fit. Sized
// to the default columns, above their min-content width, so cells are not
// crushed; a wider column choice grows past it and still scrolls.
const FILES_TABLE_MIN_WIDTH = 700;

/** Where another page wants the catalogue to open. */
export interface CatalogueTarget {
  issue?: string;
  view?: CatalogueView;
  state?: string;
  quality?: string;
}

export function CataloguePage({
  initialIssue = '',
  initialView = 'observed',
  initialState = '',
  initialQuality = '',
  onOpenMetadata,
}: {
  initialIssue?: string;
  initialView?: CatalogueView;
  initialState?: string;
  initialQuality?: string;
  onOpenMetadata?: (fileId: string) => void;
}) {
  const [view, setView] = useState('files');
  const [showing, setShowing] = useState<CatalogueView>(initialView);
  const [state, setState] = useState(initialState);
  const projected = showing !== 'observed';
  const [search, setSearch] = useState('');
  const [issue, setIssue] = useState(initialIssue);
  const [artist, setArtist] = useState<BrowseGroup | null>(null);
  const [album, setAlbum] = useState<BrowseGroup | null>(null);
  const [format, setFormat] = useState('');
  const [codec, setCodec] = useState('');
  const [quality, setQuality] = useState(initialQuality);
  const [page, setPage] = useState(1);
  const sorting = useTableSort({ initial: 'path', onSortChange: () => setPage(1) });
  const { sort, descending } = sorting;
  const [selected, setSelected] = useState<string | null>(null);
  // Presentation only. It must not reach `filter`, a query key, the selection
  // request or `useTableSort`, and nothing here may be keyed on it.
  const catalogueColumns = useCatalogueColumns();
  const { columns } = catalogueColumns;

  const group = artist ?? album;
  const groupFilter = artist
    ? { artist: artist.value ?? '' }
    : album
      ? { album: album.value ?? '' }
      : {};
  // The files endpoint takes 'asc'/'desc'; mapped here, at the query boundary.
  const direction: 'asc' | 'desc' = descending ? 'desc' : 'asc';
  const scope: CatalogueFilter = {
    search, issue, format, codec, ...groupFilter,
    ...(quality ? { quality } : {}),
    ...(state ? { state } : {}),
    ...(projected ? { view: showing } : {}),
  };
  const filter: CatalogueFilter = { ...scope, sort, direction, page, page_size: 50 };

  const { data, isPending, isFetching, error } = useQuery({
    queryKey: ['files', filter],
    queryFn: () => api.files(filter),
    enabled: view === 'files',
    // Projected pages are slower, so keep the rows while paging. Only while
    // paging: rows from another view or filter would be shown under this one's label.
    placeholderData: (previous, query) =>
      projected && samePageSet(query?.queryKey[1] as CatalogueFilter | undefined, filter)
        ? previous
        : undefined,
  });

  const browse = useQuery({
    queryKey: ['browse', view, search, page],
    queryFn: () => api.browse(view, { search, page, page_size: 50 }),
    enabled: view !== 'files',
  });

  const selection = useMutation({
    mutationFn: () => api.selection(scope),
  });

  const show = (next: CatalogueView) => {
    setShowing(next);
    // Artist and album browsing is only ever the observed catalogue.
    if (next !== 'observed') setView('files');
    selection.reset();
    setPage(1);
  };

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

  const metadata = useMetadataSummary().data;
  const [lookup, setLookup] = useState<LookupRequest | null>(null);

  const failure = error ?? browse.error;

  const filtered = !!(search || issue || format || codec || quality || group || state);
  // Filters only. Sorting, the view and the frozen selection are deliberately left alone.
  const resetFilters = () => {
    setSearch('');
    setIssue('');
    setFormat('');
    setCodec('');
    setQuality('');
    setArtist(null);
    setAlbum(null);
    setState('');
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
      <PageIntro page="catalogue" />

      <Group gap="sm" align="flex-end">
        <SegmentedControl
          data={VIEWS.map((entry) => ({ ...entry, disabled: projected && entry.value !== 'files' }))}
          value={view}
          onChange={(value) => {
            setView(value);
            setPage(1);
          }}
          w="fit-content"
        />
        <NativeSelect
          label="Showing"
          value={showing}
          onChange={(event) => show(event.currentTarget.value as CatalogueView)}
          data={Object.entries(VIEW_LABEL).map(([value, label]) => ({ value, label }))}
        />
      </Group>

      {showing !== 'observed' && (
        <>
          <ProjectedNotice view={showing} />
          <Text size="sm" c="dimmed">
            Artists and albums can only be browsed as they are now. Choose “
            {VIEW_LABEL.observed}” to browse them.
          </Text>
        </>
      )}

      {state === 'quarantined' && (
        <Group gap="xs">
          <Text size="sm">
            {projected ? 'Only files that would be set aside' : 'Only files set aside'}
          </Text>
          <Button
            size="compact-xs"
            variant="light"
            onClick={() => {
              setState('');
              setPage(1);
            }}
          >
            Show all files
          </Button>
        </Group>
      )}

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
          <Select
            label="Audio signs"
            disabled={view !== 'files'}
            data={SIGN_FILTER_OPTIONS}
            value={quality}
            onChange={(value) => {
              setQuality(value ?? '');
              setPage(1);
            }}
            w={270}
            maw="100%"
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
          <ColumnPicker
            columns={columns}
            isDefault={catalogueColumns.isDefault}
            onAdd={catalogueColumns.add}
            onRemove={catalogueColumns.remove}
            onMove={catalogueColumns.move}
            onReset={catalogueColumns.reset}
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

        {selection.error && (
          <Alert mt="sm" color="red" variant="light" title="Could not select the files">
            {selection.error.message}
          </Alert>
        )}

        {selection.data && (
          <Alert mt="sm" color="indigo" variant="light" title="Selection frozen">
            <Text size="sm">
              {selection.data.count.toLocaleString()} file
              {selection.data.count === 1 ? '' : 's'} selected across all pages.
              {selection.data.truncated && ' Truncated at the maximum selection size.'}
            </Text>
            {projected && (
              <Text size="sm">Selected from the projected view: {VIEW_LABEL[showing]}.</Text>
            )}
            <Text size="xs" c="dimmed" mt={4}>
              This is a fixed list of file ids, not a filter re-run later. To approve or reject
              changes in bulk, use Proposals.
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
              {quality ? ` matching “${signFilterLabel(quality)}”` : ''}
              {group ? ` in “${group.label}”` : ''}
              {projected ? ` (projected: ${VIEW_LABEL[showing].toLowerCase()})` : ''}
            </Text>
            {metadata?.provider.enabled && data.total > 0 && (
              <Group gap="xs">
                {metadata.lookup && (
                  <Text size="sm" c="dimmed">
                    A lookup is already running
                  </Text>
                )}
                <Button
                  variant="light"
                  size="xs"
                  disabled={metadata.lookup !== null}
                  onClick={() => setLookup({ scope: 'filter', filter: scope })}
                >
                  Look up these tracks
                </Button>
              </Group>
            )}
          </Group>

          <Card withBorder radius="md" padding={0}>
            <Table.ScrollContainer minWidth={FILES_TABLE_MIN_WIDTH}>
              <Table highlightOnHover stickyHeader>
                <Table.Thead>
                  <Table.Tr>
                    {columns.map((id) => {
                      const spec = COLUMNS[id];
                      return (
                        <SortableHeader
                          key={id}
                          label={spec.label}
                          column={spec.sortKey}
                          w={spec.width}
                          sorting={sorting}
                        />
                      );
                    })}
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {data.files.map((file) => (
                    <Row
                      key={file.id}
                      file={file}
                      columns={columns}
                      projected={projected}
                      onOpen={() => setSelected(file.id)}
                    />
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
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

      <FileDetailDrawer
        fileId={selected}
        onClose={() => setSelected(null)}
        onOpenMetadata={onOpenMetadata}
      />
      <LookupDialog request={lookup} onClose={() => setLookup(null)} />
    </Stack>
  );
}

/** Whether two listings differ only in which page they ask for. */
function samePageSet(a: CatalogueFilter | undefined, b: CatalogueFilter): boolean {
  return a !== undefined && JSON.stringify({ ...a, page: 0 }) === JSON.stringify({ ...b, page: 0 });
}

/** The row as it is on disk, so the player never queues a projected name. */
function observedFile(file: ListedFile): CatalogueFile {
  const now = (file.projected_changes ?? [])
    .filter((change) => change.field !== 'artwork')
    .map((change) => [change.field, change.observed]);
  return { ...file, ...(Object.fromEntries(now) as Partial<CatalogueFile>) };
}

function Row({
  file,
  columns,
  projected,
  onOpen,
}: {
  file: ListedFile;
  columns: readonly CatalogueColumnId[];
  projected: boolean;
  onOpen: () => void;
}) {
  const changes = projected ? (file.projected_changes ?? []) : [];
  // A change in a column that is not shown is still named, on the column every row has.
  const unseen = changes.filter((change) => !columns.some((id) => id === change.field));
  return (
    <Table.Tr style={{ cursor: 'pointer' }} onClick={onOpen}>
      {columns.map((id) => {
        const change = changes.find((entry) => entry.field === id);
        return (
          <Table.Td key={id}>
            {change && id === 'state' ? (
              <Badge color="violet" variant="light" size="sm">
                would be set aside
              </Badge>
            ) : (
              COLUMNS[id].render(id === 'playback' ? observedFile(file) : file)
            )}
            {change && (
              <Text size="xs" c="violet.3" miw={120} style={{ overflowWrap: 'anywhere' }}>
                {change.approved ? 'Changed' : 'Changed, not approved'}
                {id === 'state' ? '' : `. Now: ${change.observed ?? 'empty'}`}
              </Text>
            )}
            {id === MINIMUM_COLUMN && unseen.length > 0 && (
              <Text size="xs" c="violet.3" miw={150}>
                Also would change:{' '}
                {unseen
                  .map((entry) =>
                    entry.field === 'state' ? 'set aside' : fieldLabel(entry.field).toLowerCase(),
                  )
                  .join(', ')}
              </Text>
            )}
          </Table.Td>
        );
      })}
    </Table.Tr>
  );
}
