import { Alert, Badge, Card, Group, Loader, Progress, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, isTerminal } from '../api';

/** Background jobs and scan history. */
export function JobsPage() {
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: (query) =>
      query.state.data?.jobs.some((job) => !isTerminal(job.state)) ? 1500 : 10000,
  });
  const scans = useQuery({ queryKey: ['scans'], queryFn: api.scans, refetchInterval: 10000 });

  return (
    <Stack gap="lg">
      <Title order={2}>Jobs</Title>

      <Card withBorder radius="md" padding="md">
        <Group justify="space-between" mb="sm">
          <Text fw={600}>Recent jobs</Text>
          {jobs.isFetching && <Loader size="xs" />}
        </Group>
        {jobs.error && (
          <Alert color="red" variant="light">
            {jobs.error instanceof Error ? jobs.error.message : 'Could not load jobs'}
          </Alert>
        )}
        <Table fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Kind</Table.Th>
              <Table.Th w={110}>State</Table.Th>
              <Table.Th>Progress</Table.Th>
              <Table.Th w={160}>Started</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(jobs.data?.jobs ?? []).map((job) => (
              <Table.Tr key={job.job_id}>
                <Table.Td>{job.kind}</Table.Td>
                <Table.Td>
                  <Badge
                    size="sm"
                    variant="light"
                    color={
                      job.state === 'succeeded'
                        ? 'teal'
                        : job.state === 'failed'
                          ? 'red'
                          : job.state === 'running'
                            ? 'blue'
                            : 'gray'
                    }
                  >
                    {job.state}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  {job.state === 'running' ? (
                    <Stack gap={2}>
                      <Progress value={100} animated size="sm" />
                      <Text size="xs" c="dimmed">
                        {job.progress.stage ?? 'working'}
                      </Text>
                    </Stack>
                  ) : (
                    <Text size="xs" c="dimmed">
                      {job.progress.stage ?? '—'}
                    </Text>
                  )}
                </Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    {new Date(job.created_at).toLocaleString()}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {jobs.data?.jobs.length === 0 && (
          <Text c="dimmed" size="sm" ta="center" p="md">
            No jobs yet.
          </Text>
        )}
      </Card>

      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb="sm">
          Scan history
        </Text>
        <Table fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th w={110}>Mode</Table.Th>
              <Table.Th w={110}>Status</Table.Th>
              <Table.Th w={110}>Coverage</Table.Th>
              <Table.Th>Seen / added / updated / missing</Table.Th>
              <Table.Th w={160}>Started</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(scans.data?.scans ?? []).map((scan) => (
              <Table.Tr key={scan.id}>
                <Table.Td>{scan.mode}</Table.Td>
                <Table.Td>
                  <Badge size="sm" variant="light" color={scan.status === 'completed' ? 'teal' : 'gray'}>
                    {scan.status}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  <Badge
                    size="sm"
                    variant="light"
                    color={scan.coverage_complete ? 'teal' : 'yellow'}
                    title={
                      scan.coverage_complete
                        ? 'Every path was examined'
                        : 'Some directories were unreadable, so nothing was marked missing'
                    }
                  >
                    {scan.coverage_complete ? 'complete' : 'partial'}
                  </Badge>
                </Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed" ff="monospace">
                    {scan.files_seen} / {scan.files_added} / {scan.files_updated} / {scan.files_missing}
                  </Text>
                </Table.Td>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    {new Date(scan.started_at).toLocaleString()}
                  </Text>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {scans.data?.scans.length === 0 && (
          <Text c="dimmed" size="sm" ta="center" p="md">
            No scans yet.
          </Text>
        )}
      </Card>
    </Stack>
  );
}
