import { Alert, Badge, Button, Card, Code, Group, Loader, SimpleGrid, Stack, Table, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type ScanSummary } from '../api';
import { MetricCard } from '../components/MetricCard';

/**
 * The default landing page after a scan (CAT-08).
 *
 * Issue-driven: the counts are the navigation. Each one opens the catalogue
 * filtered to exactly those files, using the same predicate the count was
 * computed from, so the number on the card and the number in the list agree.
 */
export function OverviewPage({ onOpenFilter }: { onOpenFilter: (issue: string) => void }) {
  const client = useQueryClient();
  const { data, isPending, error } = useQuery({
    queryKey: ['overview'],
    queryFn: api.overview,
    refetchInterval: (query) =>
      query.state.data?.last_scan?.status === 'running' ? 2000 : 30000,
  });

  const scan = useMutation({
    mutationFn: (mode: 'incremental' | 'full') => api.startScan(mode),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ['overview'] });
      void client.invalidateQueries({ queryKey: ['jobs'] });
    },
  });

  if (isPending) return <Loader />;
  if (error || !data) {
    return (
      <Alert color="red" variant="light" title="Could not load the overview">
        {error instanceof Error ? error.message : 'Unknown error'}
      </Alert>
    );
  }

  const running = data.last_scan?.status === 'running';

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

      {data.last_scan && <LastScan scan={data.last_scan} />}

      <Stack gap="xs">
        <Text size="sm" fw={600} c="dimmed" tt="uppercase">
          Library
        </Text>
        <SimpleGrid cols={{ base: 2, sm: 3, lg: 4 }} spacing="md">
          {data.metrics
            .filter((m) => m.key === 'total_files')
            .map((m) => (
              <MetricCard key={m.key} metric={m} />
            ))}
        </SimpleGrid>
      </Stack>

      <Stack gap="xs">
        <Text size="sm" fw={600} c="dimmed" tt="uppercase">
          Issues found
        </Text>
        <SimpleGrid cols={{ base: 2, sm: 3, lg: 4 }} spacing="md">
          {data.metrics
            .filter((m) => m.key !== 'total_files' && m.state !== 'unavailable')
            .map((m) => (
              <MetricCard key={m.key} metric={m} onOpen={onOpenFilter} />
            ))}
        </SimpleGrid>
      </Stack>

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
