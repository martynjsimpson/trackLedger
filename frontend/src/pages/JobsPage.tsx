import {
  Alert,
  Badge,
  Card,
  Code,
  Group,
  Loader,
  Progress,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { Fragment } from 'react';
import { api, isTerminal, type ScanSummary } from '../api';

/**
 * Background jobs and scan history.
 *
 * A failure here has to explain itself. Until 0.2.3 both the job's error and
 * the scan's error were recorded in the database and returned by neither
 * endpoint, so a red FAILED badge was the whole story and the only way to find
 * out more was to read the container logs. That is not a reasonable thing to
 * ask of someone running this on a NAS.
 */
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
              <Fragment key={job.job_id}>
                <Table.Tr>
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
                {job.error && (
                  <Table.Tr>
                    <Table.Td colSpan={4} pt={0}>
                      <FailureDetail
                        title={`${job.kind} failed after ${job.attempts} attempt${job.attempts === 1 ? '' : 's'}`}
                        body={job.error}
                      />
                    </Table.Td>
                  </Table.Tr>
                )}
              </Fragment>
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
              <Fragment key={scan.id}>
                <Table.Tr>
                  <Table.Td>{scan.mode}</Table.Td>
                  <Table.Td>
                    <Badge size="sm" variant="light" color={scanColour(scan.status)}>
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
                          : 'Part of the library was not examined, so nothing was marked missing'
                      }
                    >
                      {scan.coverage_complete ? 'complete' : 'partial'}
                    </Badge>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed" ff="monospace">
                      {scan.files_seen} / {scan.files_added} / {scan.files_updated} /{' '}
                      {scan.files_missing}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed">
                      {new Date(scan.started_at).toLocaleString()}
                    </Text>
                  </Table.Td>
                </Table.Tr>
                {(scan.error || scan.errors > 0) && (
                  <Table.Tr>
                    <Table.Td colSpan={5} pt={0}>
                      <ScanFailureDetail scan={scan} />
                    </Table.Td>
                  </Table.Tr>
                )}
              </Fragment>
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

function scanColour(status: string) {
  switch (status) {
    case 'completed':
      return 'teal';
    case 'failed':
      return 'red';
    case 'cancelled':
      return 'orange';
    case 'running':
      return 'blue';
    default:
      return 'gray';
  }
}

/** A recorded failure, shown in full rather than summarised away. */
function FailureDetail({
  title,
  body,
  colour = 'red',
}: {
  title: string;
  body: string;
  colour?: string;
}) {
  return (
    <Alert color={colour} variant="light" title={title} p="xs">
      <Code block fz="xs" style={{ maxHeight: 220, overflow: 'auto', whiteSpace: 'pre-wrap' }}>
        {body}
      </Code>
    </Alert>
  );
}

function ScanFailureDetail({ scan }: { scan: ScanSummary }) {
  const inaccessible = scan.inaccessible_paths ?? [];
  const failed = scan.status === 'failed';

  // A scan that finished with per-file errors is not a failed scan: those files
  // are recorded with their reason and everything else was catalogued. Saying
  // otherwise would make a working scan look broken.
  const title = failed
    ? 'The scan stopped before it finished'
    : `${scan.errors} file${scan.errors === 1 ? '' : 's'} could not be read`;

  const lines = [
    scan.error,
    ...inaccessible.map((entry) => `${entry.path}: ${entry.error}`),
  ].filter(Boolean) as string[];

  if (lines.length === 0) {
    return (
      <Alert color="yellow" variant="light" title={title} p="xs">
        <Text size="xs">
          The files are listed in the catalogue with their state. Nothing was marked missing.
        </Text>
      </Alert>
    );
  }

  return <FailureDetail title={title} body={lines.join('\n')} colour={failed ? 'red' : 'yellow'} />;
}
