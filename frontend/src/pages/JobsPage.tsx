import {
  Alert,
  Badge,
  Button,
  Card,
  Code,
  Collapse,
  Group,
  Loader,
  Progress,
  Stack,
  Table,
  Text,
  Title,
  UnstyledButton,
} from '@mantine/core';
import { useDisclosure } from '@mantine/hooks';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Fragment } from 'react';
import { api, isTerminal, type Job, type ScanSummary } from '../api';

/**
 * Background jobs and scan history.
 *
 * A failure here has to explain itself. Until 0.2.3 both the job's error and
 * the scan's error were recorded in the database and returned by neither
 * endpoint, so a red FAILED badge was the whole story and the only way to find
 * out more was to read the container logs. That is not a reasonable thing to
 * ask of someone running this on a NAS.
 *
 * It does not follow that the whole error belongs on screen at all times. A
 * real library produces a failure line per unreadable file, and a wall of red
 * above the scan history buries the thing you came to look at. Each failure is
 * one line until you ask for it.
 */
export function JobsPage() {
  const client = useQueryClient();
  const refresh = () => {
    void client.invalidateQueries({ queryKey: ['jobs'] });
    void client.invalidateQueries({ queryKey: ['scans'] });
    void client.invalidateQueries({ queryKey: ['overview'] });
  };
  const cancel = useMutation({ mutationFn: api.cancelJob, onSuccess: refresh });
  const retry = useMutation({ mutationFn: api.retryJob, onSuccess: refresh });

  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: (query) =>
      query.state.data?.jobs.some((job) => !isTerminal(job.state)) ? 1500 : 10000,
  });
  const scans = useQuery({ queryKey: ['scans'], queryFn: api.scans, refetchInterval: 10000 });
  const controlError = cancel.error ?? retry.error;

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
        {controlError && (
          <Alert color="red" variant="light" mb="sm">
            {controlError instanceof Error ? controlError.message : 'The request failed'}
          </Alert>
        )}
        <Table fz="sm">
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Kind</Table.Th>
              <Table.Th w={110}>State</Table.Th>
              <Table.Th>Progress</Table.Th>
              <Table.Th w={90}>Elapsed</Table.Th>
              <Table.Th w={160}>Started</Table.Th>
              <Table.Th w={90} />
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {(jobs.data?.jobs ?? []).map((job) => (
              <Fragment key={job.job_id}>
                <Table.Tr>
                  <Table.Td>
                    {job.kind}
                    {job.subject && <details>
                      <summary>{job.subject.path?.split('/').pop() || job.subject.file_id}</summary>
                      {job.subject.path && <Text size="xs">{job.subject.current_path ? 'Current path' : 'Path at enqueue'}: {job.subject.path}</Text>}
                      <Text size="xs">File {job.subject.file_id} · Revision {job.subject.revision_id}</Text>
                    </details>}
                  </Table.Td>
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
                    <Text size="xs" c="dimmed" ff="monospace">
                      {elapsed(job)}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <Text size="xs" c="dimmed">
                      {new Date(job.created_at).toLocaleString()}
                    </Text>
                  </Table.Td>
                  <Table.Td>
                    <JobControls
                      job={job}
                      onCancel={() => cancel.mutate(job.job_id)}
                      onRetry={() => retry.mutate(job.job_id)}
                      busy={cancel.isPending || retry.isPending}
                    />
                  </Table.Td>
                </Table.Tr>
                {job.error && (
                  <Table.Tr>
                    <Table.Td colSpan={6} pt={0}>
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

/**
 * How long a job has been running, or ran for (JOB-01).
 *
 * Derived in the client rather than served, because a server-computed elapsed
 * time is stale the moment it is serialised and a running job's would freeze
 * between polls.
 */
function elapsed(job: Job): string {
  if (!job.started_at) return '—';
  const from = new Date(job.started_at).getTime();
  const to = job.finished_at ? new Date(job.finished_at).getTime() : Date.now();
  const seconds = Math.max(0, Math.round((to - from) / 1000));
  if (seconds < 60) return `${seconds}s`;
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
  const hours = Math.floor(minutes / 60);
  return `${hours}h ${minutes % 60}m`;
}

/**
 * Stop a job, or run a finished one again.
 *
 * Cancellation has worked in the queue since 0.2 — the worker stops at the
 * next item boundary and keeps what it has already committed — but nothing
 * exposed it until 0.2.4, so the only way to stop a scan of 50,000 files was
 * to restart the container. PRD §8.2 requires cancellation in this release.
 */
function JobControls({
  job,
  onCancel,
  onRetry,
  busy,
}: {
  job: Job;
  onCancel: () => void;
  onRetry: () => void;
  busy: boolean;
}) {
  if (job.state === 'queued' || job.state === 'running') {
    return (
      <Button size="compact-xs" variant="default" disabled={busy} onClick={onCancel}>
        Cancel
      </Button>
    );
  }
  if (job.state === 'cancel_requested') {
    return (
      <Text size="xs" c="dimmed">
        Stopping…
      </Text>
    );
  }
  if (job.state === 'failed' || job.state === 'cancelled') {
    return (
      <Button size="compact-xs" variant="default" disabled={busy} onClick={onRetry}>
        Retry
      </Button>
    );
  }
  return null;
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

/**
 * A recorded failure: the headline always, the detail on request.
 *
 * Collapsed it still carries the first line, so the common case — one failure,
 * one short reason — is answered without a click. Nothing is summarised away:
 * expanding shows exactly what was recorded.
 */
function FailureDetail({
  title,
  body,
  colour = 'red',
}: {
  title: string;
  body: string;
  colour?: string;
}) {
  const [open, { toggle }] = useDisclosure(false);
  const lines = body.split('\n').filter((line) => line.trim().length > 0);
  const hidden = Math.max(lines.length - 1, 0);

  return (
    <Alert color={colour} variant="light" p="xs">
      <UnstyledButton onClick={toggle} w="100%" aria-expanded={open}>
        <Group gap="xs" wrap="nowrap" align="baseline">
          <Text size="xs" c="dimmed" w={10} style={{ flexShrink: 0 }}>
            {open ? '▾' : '▸'}
          </Text>
          <Text size="xs" fw={600} style={{ flexShrink: 0 }}>
            {title}
          </Text>
          {!open && (
            <Text size="xs" c="dimmed" truncate="end" style={{ flex: 1, minWidth: 0 }}>
              {lines[0]}
            </Text>
          )}
          {!open && hidden > 0 && (
            <Text size="xs" c="dimmed" style={{ flexShrink: 0 }}>
              +{hidden} more
            </Text>
          )}
        </Group>
      </UnstyledButton>
      <Collapse expanded={open}>
        <Code
          block
          fz="xs"
          mt="xs"
          style={{ maxHeight: 220, overflow: 'auto', whiteSpace: 'pre-wrap' }}
        >
          {body}
        </Code>
      </Collapse>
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
      <Alert color="yellow" variant="light" p="xs">
        <Group gap="xs" wrap="nowrap" align="baseline">
          <Text size="xs" fw={600} style={{ flexShrink: 0 }}>
            {title}
          </Text>
          <Text size="xs" c="dimmed" truncate="end" style={{ flex: 1, minWidth: 0 }}>
            They are listed in the catalogue with their state. Nothing was marked missing.
          </Text>
        </Group>
      </Alert>
    );
  }

  return <FailureDetail title={title} body={lines.join('\n')} colour={failed ? 'red' : 'yellow'} />;
}
