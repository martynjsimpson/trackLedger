import { Alert, Badge, Button, Card, Code, Group, Loader, Progress, SimpleGrid, Stack, Table, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, isTerminal, type Distribution, type ScanSummary } from '../api';
import { MetricCard } from '../components/MetricCard';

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
const COMPOSITION_METRICS = ['total_files', 'audio_files', 'unsupported'];

export function OverviewPage({ onOpenFilter }: { onOpenFilter: (issue: string) => void }) {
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
            .filter((m) => !COMPOSITION_METRICS.includes(m.key) && m.state !== 'unavailable')
            .map((m) => (
              <MetricCard key={m.key} metric={m} onOpen={onOpenFilter} />
            ))}
        </SimpleGrid>
      </Stack>

      {distribution.data && <Distributions data={distribution.data} />}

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
  const bitrateTotal = data.bitrate.reduce((sum, row) => sum + row.files, 0);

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
            />
          ))}
        </Stack>
      </Card>

      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb={2}>
          Bitrate
        </Text>
        <Text size="xs" c="dimmed" mb="sm">
          Measured from the audio frames, not read from a tag.
        </Text>
        <Stack gap={6}>
          {data.bitrate.map((row) => (
            <Bar key={row.label} label={row.label} value={row.files} total={bitrateTotal} />
          ))}
        </Stack>
      </Card>
    </SimpleGrid>
  );
}

function Bar({
  label,
  value,
  total,
  muted,
}: {
  label: string;
  value: number;
  total: number;
  muted?: boolean;
}) {
  const percent = total > 0 ? (value / total) * 100 : 0;
  return (
    <Group gap="sm" wrap="nowrap">
      <Text size="xs" c={muted ? 'dimmed' : undefined} w={140} truncate="end" ff="monospace">
        {label}
      </Text>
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

function LastScan({ scan }: { scan: ScanSummary }) {
  const incomplete = !scan.coverage_complete;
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

      {incomplete && (
        <Alert color="yellow" variant="light" title="Coverage was incomplete">
          <Text size="sm">
            Some directories could not be read, so no file has been marked missing. An unreadable
            directory is not an absent one.
          </Text>
          {scan.inaccessible_paths && scan.inaccessible_paths.length > 0 && (
            <Table mt="xs" fz="xs" verticalSpacing={2}>
              <Table.Tbody>
                {scan.inaccessible_paths.slice(0, 5).map((entry) => (
                  <Table.Tr key={entry.path}>
                    <Table.Td ff="monospace">{entry.path}</Table.Td>
                    <Table.Td c="dimmed">{entry.error}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          )}
        </Alert>
      )}

      <Group gap="xl" mt="sm">
        {(
          [
            ['Seen', scan.files_seen],
            ['Added', scan.files_added],
            ['Updated', scan.files_updated],
            ['Unchanged', scan.files_unchanged],
            ['Missing', scan.files_missing],
            ['Errors', scan.errors],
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
    </Card>
  );
}
