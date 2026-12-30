import { Alert, Badge, Button, Card, Code, Group, Loader, Progress, SimpleGrid, Stack, Table, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, isTerminal, type Distribution, type ScanSummary, type WorkspaceTarget } from '../api';
import { MetricCard } from '../components/MetricCard';
import { SignsToCheck } from '../components/SignsToCheck';
import { WorkspaceSummary } from '../components/WorkspaceSummary';

/**
 * The default landing page after a scan (CAT-08).
 *
 * Issue-driven: the counts are the navigation. Each one opens the catalogue
 * filtered to exactly those files, using the same predicate the count was
 * computed from, so the number on the card and the number in the list agree.
 */
/**
 * Composition of the library, not problems with it. Unsupported files belong
 * here rather than in the issue counts: a playlist has no artist, and saying
 * so in a tile headed "Missing artist" turns a real figure into noise.
 */
/**
 * Analysis-derived metrics, from release 0.3.
 *
 * Grouped apart from the scan's issue counts because they answer a different
 * question and go stale independently: a library scanned a minute ago and
 * never analysed is a normal state. They open the Duplicates workspace rather
 * than a filtered file list, because "identical copies" is not a property of a
 * single file.
 */
const DUPLICATE_METRICS = ['duplicate_groups'];

// Counted under "Where things stand" instead, from the same list the Duplicates page shows.
const REPLACED_METRICS = ['duplicate_candidates'];

const COMPOSITION_METRICS = [
  'total_files',
  'audio_files',
  'unsupported',
  // The breakdown of "not analysed", added in 0.2.5. Before it, a WAV master
  // and a cover image were both simply "unsupported", so "you have 132 WAVs"
  // was a fact the catalogue held and could not report. These four partition
  // the figure above exactly.
  'awaiting_analysis',
  'unsupported_audio',
  'ancillary',
  'other_files',
];

export function OverviewPage({
  onOpenFilter,
  onOpen,
}: {
  onOpenFilter: (issue: string) => void;
  onOpen?: (target: WorkspaceTarget) => void;
}) {
  const client = useQueryClient();
  const { data, isPending, error } = useQuery({
    queryKey: ['overview'],
    queryFn: api.overview,
    refetchInterval: (query) =>
      query.state.data?.last_scan?.status === 'running' ? 2000 : 30000,
  });

  const refresh = () => {
    void client.invalidateQueries({ queryKey: ['overview'] });
    void client.invalidateQueries({ queryKey: ['jobs'] });
    void client.invalidateQueries({ queryKey: ['scans'] });
  };

  const scan = useMutation({
    mutationFn: (mode: 'incremental' | 'full') => api.startScan(mode),
    onSuccess: refresh,
  });

  // The scan is started here, so it has to be stoppable here. Finding the job
  // on another page to stop something you began on this one is the kind of
  // detour that makes people reach for the container instead.
  const runningJob = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: 5000,
    select: (data) =>
      data.jobs.find((job) => job.kind === 'library_scan' && !isTerminal(job.state)),
  });

  const cancel = useMutation({
    mutationFn: (jobId: string) => api.cancelJob(jobId),
    onSuccess: refresh,
  });

  const distribution = useQuery({ queryKey: ['distribution'], queryFn: api.distribution });

  if (isPending) return <Loader />;
  if (error || !data) {
    return (
      <Alert color="red" variant="light" title="Could not load the overview">
        {error instanceof Error ? error.message : 'Unknown error'}
      </Alert>
    );
  }

  const running = data.last_scan?.status === 'running';
  const stoppable = runningJob.data;

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-start">
        <Stack gap={2}>
          <Title order={2}>Overview</Title>
          <Text c="dimmed" size="sm">
            {data.library
              ? `${data.library.name} · ${data.library.root_path}`
              : 'No library configured yet'}
          </Text>
        </Stack>
        <Group gap="sm">
          <Button
            variant="default"
            loading={scan.isPending}
            disabled={running || !data.library}
            onClick={() => scan.mutate('incremental')}
          >
            Scan for changes
          </Button>
          <Button
            variant="default"
            loading={scan.isPending}
            disabled={running || !data.library}
            onClick={() => scan.mutate('full')}
          >
            Full verification scan
          </Button>
          {stoppable && (
            <Button
              color="red"
              variant="light"
              loading={cancel.isPending}
              disabled={stoppable.state === 'cancel_requested'}
              onClick={() => cancel.mutate(stoppable.job_id)}
            >
              {stoppable.state === 'cancel_requested' ? 'Stopping…' : 'Stop scan'}
            </Button>
          )}
        </Group>
      </Group>

      {!data.library && (
        <Alert color="yellow" variant="light" title="No library configured">
          The library is created by the migration task from the deployment&apos;s environment, so
          this should not happen. Check that <Code>migrate</Code> completed successfully, then
          redeploy the stack to run it again. Its log line is{' '}
          <Code>library_provisioned</Code>.
        </Alert>
      )}

      {scan.isError && (
        <Alert color="red" variant="light" title="Could not start the scan">
          {scan.error instanceof Error ? scan.error.message : 'Unknown error'}
        </Alert>
      )}

      {cancel.isError && (
        <Alert color="red" variant="light" title="Could not stop the scan">
          {cancel.error instanceof Error ? cancel.error.message : 'Unknown error'}
        </Alert>
      )}

      {runningJob.data?.state === 'cancel_requested' && (
        <Alert color="orange" variant="light" title="Stopping the scan">
          The worker finishes the file it is on and then stops. Everything catalogued so far is
          kept, and nothing will be marked missing from an incomplete scan.
        </Alert>
      )}

      {data.last_scan && <LastScan scan={data.last_scan} />}

      {(() => {
        const waiting = data.metrics.find((m) => m.key === 'awaiting_analysis');
        if (!waiting?.count) return null;
        return (
          <Alert color="blue" variant="light" title="Newly supported files are waiting">
            <Text size="sm">
              {waiting.count.toLocaleString()} file{waiting.count === 1 ? '' : 's'} in a format
              this release reads were inventoried before it could read them. Their size and
              modification time have not changed, so run <strong>Scan for changes</strong> to
              have them analysed. This figure reaches zero when they have been.
            </Text>
          </Alert>
        );
      })()}

      {data.library && (
        <WorkspaceSummary
          onOpen={onOpen}
          onScan={() => {
            // A second press while one is running would be refused.
            if (!running) scan.mutate('incremental');
          }}
          scanBusy={scan.isPending || running}
        />
      )}

      <Stack gap="xs">
        <Text size="sm" fw={600} c="dimmed" tt="uppercase">
          Library
        </Text>
        <SimpleGrid cols={{ base: 2, sm: 3, lg: 4 }} spacing="md">
          {data.metrics
            .filter((m) => COMPOSITION_METRICS.includes(m.key))
            .map((m) => (
              <MetricCard key={m.key} metric={m} onOpen={onOpenFilter} />
            ))}
        </SimpleGrid>
      </Stack>

      <Stack gap="xs">
        <Text size="sm" fw={600} c="dimmed" tt="uppercase">
          Issues found
        </Text>
        <SimpleGrid cols={{ base: 2, sm: 3, lg: 4 }} spacing="md">
          {data.metrics
            .filter(
              (m) =>
                !COMPOSITION_METRICS.includes(m.key) &&
                !DUPLICATE_METRICS.includes(m.key) &&
                !REPLACED_METRICS.includes(m.key) &&
                m.state !== 'unavailable',
            )
            .map((m) => (
              <MetricCard key={m.key} metric={m} onOpen={onOpenFilter} />
            ))}
        </SimpleGrid>
      </Stack>

      {data.library && (
        <SignsToCheck
          onOpen={(quality) => onOpen?.({ page: 'catalogue', filters: { quality } })}
        />
      )}

      <Stack gap="xs">
        <Text size="sm" fw={600} c="dimmed" tt="uppercase">
          Duplicates
        </Text>
        <SimpleGrid cols={{ base: 2, sm: 3, lg: 4 }} spacing="md">
          {data.metrics
            .filter((m) => DUPLICATE_METRICS.includes(m.key))
            .map((m) => (
              // `filter` is null on these, so MetricCard renders them as
              // unclickable. They are handed an explicit opener instead, which
              // navigates to the Duplicates workspace rather than filtering a
              // file list that cannot express "identical copies".
              <MetricCard
                key={m.key}
                metric={{ ...m, filter: m.state === 'ok' ? m.key : null }}
                onOpen={onOpenFilter}
              />
            ))}
        </SimpleGrid>
      </Stack>

      {distribution.error && (
        <Alert color="red" variant="light" title="Could not load formats and bitrates">
          {distribution.error.message}
        </Alert>
      )}
      {distribution.data && <Distributions data={distribution.data} />}

      {data.metrics.some((m) => m.state === 'unavailable') && (
        <Stack gap="xs">
          <Text size="sm" fw={600} c="dimmed" tt="uppercase">
            Later releases
          </Text>
          <SimpleGrid cols={{ base: 2, sm: 3, lg: 4 }} spacing="md">
            {data.metrics
              .filter((m) => m.state === 'unavailable')
              .map((m) => (
                <MetricCard key={m.key} metric={m} />
              ))}
          </SimpleGrid>
        </Stack>
      )}
    </Stack>
  );
}

/**
 * Format and bitrate distribution (CAT-06).
 *
 * Bars rather than numbers alone, because the shape is the point: what you
 * want from this is "most of the library is 320" or "there is a long tail of
 * 128s", which a column of figures does not convey at a glance.
 *
 * Formats count everything inventoried, not only the audio — that is what
 * tells you the library holds WAVs and cover images this release does not
 * analyse. Bitrates count audio only, because nothing else has one.
 */
function Distributions({ data }: { data: Distribution }) {
  const formatTotal = data.formats.reduce((sum, row) => sum + row.files, 0);
  const codecTotal = data.codecs.reduce((sum, row) => sum + row.files, 0);

  return (
    <SimpleGrid cols={{ base: 1, md: 2 }} spacing="md">
      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb={2}>
          Formats
        </Text>
        <Text size="xs" c="dimmed" mb="sm">
          Every file inventoried. Greyed rows are not analysed in this release.
        </Text>
        <Stack gap={6}>
          {data.formats.slice(0, 10).map((row) => (
            <Bar
              key={row.extension}
              label={row.extension}
              value={row.files}
              total={formatTotal}
              muted={!row.analysed}
              // Supported but not yet read is a real and temporary state after
              // an upgrade, and it needs a different answer from "cannot be
              // read": one means run a scan, the other means nothing to do.
              note={row.supported && !row.analysed ? 'supported — not yet scanned' : undefined}
            />
          ))}
        </Stack>
      </Card>

      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb={2}>
          Codecs
        </Text>
        <Text size="xs" c="dimmed" mb="sm">
          An extension is not a codec. M4A splits into AAC and ALAC, which are
          not comparable.
        </Text>
        <Stack gap={6}>
          {data.codecs.map((row) => (
            <Bar
              key={`${row.container ?? '?'}-${row.codec ?? '?'}`}
              label={codecLabel(row.container, row.codec)}
              value={row.files}
              total={codecTotal}
              badge={row.lossless ? 'lossless' : undefined}
              note={
                row.bit_depth_range
                  ? `${String(row.bit_depth_range[0])}–${String(row.bit_depth_range[1])}-bit`
                  : undefined
              }
            />
          ))}
          {data.codecs.length === 0 && (
            <Text size="xs" c="dimmed">
              Nothing analysed yet.
            </Text>
          )}
        </Stack>
      </Card>

      {data.bitrate_by_codec.map((group) => (
        <Card withBorder radius="md" padding="md" key={group.codec}>
          <Text fw={600} mb={2}>
            Bitrate — {group.label}
          </Text>
          <Text size="xs" c="dimmed" mb="sm">
            {group.codec === 'mp3'
              ? 'Measured from the audio frames, not read from a tag. The 192 kbps threshold on the cards above is this distribution.'
              : 'Within this codec only. A bitrate from one codec does not compare with another.'}
          </Text>
          <Stack gap={6}>
            {group.bands.map((row) => (
              <Bar
                key={row.label}
                label={row.label}
                value={row.files}
                total={group.bands.reduce((sum, band) => sum + band.files, 0)}
              />
            ))}
          </Stack>
        </Card>
      ))}
    </SimpleGrid>
  );
}

/** "MP3", "FLAC", "M4A / AAC". The container alone is not enough for MP4. */
function codecLabel(container: string | null, codec: string | null): string {
  if (container === null) return codec ?? 'unknown';
  const shown = container === 'mp4' ? 'M4A' : container.toUpperCase();
  if (codec === null || codec === container) return shown;
  return `${shown} / ${codec.toUpperCase()}`;
}

function Bar({
  label,
  value,
  total,
  muted,
  badge,
  note,
}: {
  label: string;
  value: number;
  total: number;
  muted?: boolean;
  badge?: string;
  note?: string;
}) {
  const percent = total > 0 ? (value / total) * 100 : 0;
  return (
    <Group gap="sm" wrap="nowrap">
      <Group gap={4} w={170} wrap="nowrap">
        <Text size="xs" c={muted ? 'dimmed' : undefined} truncate="end" ff="monospace">
          {label}
        </Text>
        {badge && (
          <Badge color="violet" variant="light" size="xs">
            {badge}
          </Badge>
        )}
        {note && (
          <Text size="xs" c="dimmed" truncate="end">
            {note}
          </Text>
        )}
      </Group>
      <Progress
        value={percent}
        size="sm"
        color={muted ? 'gray' : 'indigo'}
        style={{ flex: 1 }}
        aria-label={`${label}: ${String(value)} files`}
      />
      <Text size="xs" c="dimmed" w={70} ta="right" ff="monospace">
        {value.toLocaleString()}
      </Text>
    </Group>
  );
}

const UNREADABLE_SHOWN = 5;

function LastScan({ scan }: { scan: ScanSummary }) {
  // The API sends every unreadable directory, so the array length is the total.
  const unreadable = scan.inaccessible_paths?.length ?? 0;
  const incomplete = !scan.coverage_complete && unreadable > 0;
  // A failed scan that saw no files has no counts worth showing.
  const uncounted = scan.status === 'failed' && scan.files_seen === 0;
  const hidden = Math.max(0, unreadable - UNREADABLE_SHOWN);
  return (
    <Card withBorder radius="md" padding="md">
      <Group justify="space-between" mb={incomplete ? 'sm' : 0} wrap="nowrap">
        <Group gap="sm">
          <Text fw={600}>Last scan</Text>
          <Badge
            variant="light"
            color={
              scan.status === 'completed' ? 'teal' : scan.status === 'running' ? 'blue' : 'red'
            }
          >
            {scan.status}
          </Badge>
          <Badge variant="default">{scan.mode}</Badge>
        </Group>
        <Text size="xs" c="dimmed">
          {new Date(scan.started_at).toLocaleString()}
        </Text>
      </Group>

      {scan.status === 'failed' && scan.error && (
        <Alert color="red" variant="light" title="This scan did not finish" mt="sm">
          <Text size="sm">{scan.error}</Text>
        </Alert>
      )}

      {incomplete && (
        <Alert color="yellow" variant="light" title="Coverage was incomplete">
          <Text size="sm">
            Some directories could not be read, so no file has been marked missing. An unreadable
            directory is not an absent one.
          </Text>
          {scan.inaccessible_paths && scan.inaccessible_paths.length > 0 && (
            <Table mt="xs" fz="xs" verticalSpacing={2}>
              <Table.Tbody>
                {scan.inaccessible_paths.slice(0, UNREADABLE_SHOWN).map((entry) => (
                  <Table.Tr key={entry.path}>
                    <Table.Td ff="monospace">{entry.path}</Table.Td>
                    <Table.Td c="dimmed">{entry.error}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
          {hidden > 0 && (
            <Text size="xs" mt={4}>
              Showing {UNREADABLE_SHOWN} of {unreadable.toLocaleString()} unreadable directories;{' '}
              {hidden.toLocaleString()} more {hidden === 1 ? 'is' : 'are'} not shown here.
            </Text>
          )}
        </Alert>
      )}

      {!uncounted && (
        <Group gap="xl" mt="sm">
          {(
            [
              // Seen is the sum of the five that follow it. Before 0.2.5 an
              // unsupported file incremented Seen alone, so a 50,140-file scan
              // reported 43,464 added and 38 unchanged and looked as though
              // 6,638 files had gone missing. Nothing was lost; the breakdown
              // had nowhere to put them.
              ['Seen', scan.files_seen],
              ['Added', scan.files_added],
              ['Updated', scan.files_updated],
              ['Unchanged', scan.files_unchanged],
              ['Newly readable', scan.files_promoted],
              ['Not analysed', scan.files_unsupported],
              ['Failed', scan.files_failed],
              ['Missing', scan.files_missing],
            ] as const
          ).map(([label, value]) => (
            <Stack key={label} gap={0}>
              <Text size="xs" c="dimmed">
                {label}
              </Text>
              <Text fw={600}>{value.toLocaleString()}</Text>
            </Stack>
          ))}
        </Group>
      )}
    </Card>
  );
}
