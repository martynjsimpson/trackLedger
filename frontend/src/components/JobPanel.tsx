import { useState } from 'react';
import {
  Alert,
  Button,
  Card,
  Code,
  Group,
  Progress,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, isTerminal } from '../api';

/**
 * Synthetic background job control.
 *
 * The mechanism the release requires: start a harmless job and watch its whole
 * lifecycle. The job sleeps in checkpointed steps and touches no files, so this
 * proves the browser → web → API → PostgreSQL → worker path works without doing
 * anything to the music library.
 */

const STATE_COLOUR: Record<string, string> = {
  queued: 'gray',
  running: 'blue',
  succeeded: 'teal',
  failed: 'red',
  cancelled: 'orange',
  cancel_requested: 'orange',
};

export function JobPanel() {
  const [jobId, setJobId] = useState<string | null>(null);
  const queryClient = useQueryClient();

  const enqueue = useMutation({
    mutationFn: () => api.enqueueSyntheticJob(5, 0.4),
    onSuccess: (result) => {
      setJobId(result.job_id);
      void queryClient.invalidateQueries({ queryKey: ['system-status'] });
    },
  });

  const { data: job } = useQuery({
    queryKey: ['job', jobId],
    queryFn: () => {
      if (!jobId) throw new Error('no job selected');
      return api.job(jobId);
    },
    enabled: jobId !== null,
    // Poll briskly while the job is live, then stop. No point polling a job
    // that has reached a terminal state.
    refetchInterval: (query) =>
      query.state.data && isTerminal(query.state.data.state) ? false : 500,
  });

  const progressPercent =
    job?.progress.current != null && job.progress.total
      ? (job.progress.current / job.progress.total) * 100
      : 0;

  return (
    <Card withBorder radius="md" padding="lg">
      <Group justify="space-between" mb="md">
        <Title order={3}>Synthetic background job</Title>
        <Button
          onClick={() => enqueue.mutate()}
          loading={enqueue.isPending}
          disabled={job != null && !isTerminal(job.state)}
        >
          Run a test job
        </Button>
      </Group>

      <Text size="sm" c="dimmed" mb="md">
        Enqueues a no-op job that sleeps in checkpointed steps. It touches no files and reads no
        music. Running it proves the browser, web, API, database and worker all communicate.
      </Text>

      {enqueue.isError && (
        <Alert color="red" title="Could not enqueue the job" variant="light" mb="md">
          {enqueue.error instanceof Error ? enqueue.error.message : 'Unknown error'}
        </Alert>
      )}

      {job && (
        <Stack gap="sm">
          <Group gap="sm">
            <Text size="sm" fw={500}>
              State:
            </Text>
            <Text size="sm" c={STATE_COLOUR[job.state] ?? 'gray'} fw={600}>
              {job.state}
            </Text>
            <Text size="sm" c="dimmed">
              attempt {job.attempts} of {job.max_attempts}
            </Text>
          </Group>

          <Progress
            value={progressPercent}
            animated={!isTerminal(job.state)}
            color={job.state === 'failed' ? 'red' : job.state === 'succeeded' ? 'teal' : 'blue'}
            aria-label="Job progress"
          />
          <Text size="xs" c="dimmed">
            {job.progress.stage ?? 'waiting to be claimed by a worker'}
            {job.progress.total
              ? ` — ${String(job.progress.current ?? 0)}/${String(job.progress.total)}`
              : ''}
          </Text>

          {job.error && (
            <Alert color="red" variant="light" title="Job failed">
              <Code>{job.error}</Code>
            </Alert>
          )}

          <Table verticalSpacing={4} fz="xs">
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Event</Table.Th>
                <Table.Th>When</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {job.events.map((event, index) => (
                <Table.Tr key={`${event.event}-${String(index)}`}>
                  <Table.Td>
                    <Code>{event.event}</Code>
                  </Table.Td>
                  <Table.Td c="dimmed">{new Date(event.at).toLocaleTimeString()}</Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>

          <Text size="xs" c="dimmed" ff="monospace">
            job {job.job_id}
          </Text>
        </Stack>
      )}
    </Card>
  );
}
