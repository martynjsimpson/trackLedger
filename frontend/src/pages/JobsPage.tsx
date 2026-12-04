import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  Progress,
  Stack,
  Table,
  Text,
  Title,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { api, type JobActivity } from '../api';

type Pane = 'running' | 'history' | 'queued';
const date = (value: string | null) => (value ? new Date(value).toLocaleString() : '—');

function duration(job: JobActivity, now: number) {
  if (!job.started_at) return '—';
  const end = job.finished_at ? Date.parse(job.finished_at) : now;
  const seconds = Math.max(0, Math.floor((end - Date.parse(job.started_at)) / 1000));
  return seconds < 60 ? `${seconds}s` : `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
}

function Activity({ pane }: { pane: Pane }) {
  const history = pane === 'history';
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<Record<string, string>>({});
  const [sort, setSort] = useState(history ? 'finished_at' : 'started_at');
  const [descending, setDescending] = useState(true);
  const filter = (key: string, value: string) => {
    setPage(1);
    setFilters((old) => ({ ...old, [key]: value }));
  };
  const params = new URLSearchParams({
    pane,
    page: String(page),
    sort,
    descending: String(descending),
  });
  Object.entries(filters).forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  const query = useQuery({
    queryKey: ['job-activity', params.toString()],
    queryFn: () => api.jobActivity(params.toString()),
    refetchInterval: history ? 5000 : 1500,
  });
  const control = useMutation({
    mutationFn: (job: JobActivity) =>
      job.state === 'failed' ? api.retryJob(job.job_id) : api.cancelJob(job.job_id),
    onSuccess: () => client.invalidateQueries({ queryKey: ['job-activity'] }),
  });
  const pages = Math.max(1, Math.ceil((query.data?.total ?? 0) / 25));
  const [now, setNow] = useState(Date.now);
  const ticking = pane === 'running' && !!query.data?.jobs.length;
  useEffect(() => {
    if (!ticking) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [ticking]);
  if (query.data && page > pages) setPage(pages);
  const header = (key: string, label: string) => (
    <Table.Th aria-sort={sort === key ? (descending ? 'descending' : 'ascending') : undefined}>
      <button
        onClick={() => {
          setDescending(sort === key ? !descending : true);
          setSort(key);
          setPage(1);
        }}
      >
        {label}
        {sort === key ? (descending ? ' ↓' : ' ↑') : ''}
      </button>
    </Table.Th>
  );
  return (
    <Card withBorder>
      <Stack>
        <Title order={3}>
          {history ? 'Job History' : pane === 'queued' ? 'Queued Jobs' : 'Running Jobs'}
        </Title>
        <Group>
          <label>
            Task{' '}
            <input
              placeholder="Task name"
              value={filters.task ?? ''}
              onChange={(e) => filter('task', e.target.value)}
            />
          </label>
          <label>
            Mode{' '}
            <select onChange={(e) => filter('mode', e.target.value)}>
              <option value="">All</option>
              <option>full</option>
              <option>incremental</option>
            </select>
          </label>
          {pane === 'running' && (
            <label>
              Status{' '}
              <select onChange={(e) => filter('state', e.target.value)}>
                <option value="">All</option>
                <option value="running">Running</option>
                <option value="cancel_requested">Cancelling</option>
              </select>
            </label>
          )}
          {history && (
            <>
              <label>
                Status{' '}
                <select onChange={(e) => filter('state', e.target.value)}>
                  <option value="">All</option>
                  <option>succeeded</option>
                  <option>failed</option>
                </select>
              </label>
              <label>
                Finished since{' '}
                <input type="date" onChange={(e) => filter('since', e.target.value)} />
              </label>
            </>
          )}
          <label>
            Coverage{' '}
            <select onChange={(e) => filter('coverage', e.target.value)}>
              <option value="">All</option>
              <option value="true">Complete</option>
              <option value="false">Partial</option>
            </select>
          </label>
        </Group>
        {(query.error || control.error) && (
          <Alert color="red">{(query.error ?? control.error)?.message}</Alert>
        )}
        <Table.ScrollContainer minWidth={760}>
          <Table>
            <Table.Thead>
              <Table.Tr>
                {header('kind', 'Task')}
                {header('mode', 'Mode')}
                {header('state', 'Status')}
                {header('coverage', 'Coverage')}
                <Table.Th>{history ? 'Result' : 'Progress'}</Table.Th>
                {header('duration', history ? 'Duration' : 'Elapsed')}
                {header('started_at', 'Started')}
                {history && header('finished_at', 'Finished')}
                <Table.Th />
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {query.data?.jobs.map((job) => (
                <Table.Tr key={job.job_id}>
                  <Table.Td>
                    {job.kind}
                    {job.subject && (
                      <details>
                        <summary>
                          {job.subject.path?.split('/').pop() || job.subject.file_id}
                        </summary>
                        {job.subject.path && (
                          <Text size="xs">
                            {job.subject.current_path ? 'Current path' : 'Path at enqueue'}:{' '}
                            {job.subject.path}
                          </Text>
                        )}
                        <Text size="xs">
                          File {job.subject.file_id} · Revision {job.subject.revision_id}
                        </Text>
                      </details>
                    )}
                  </Table.Td>
                  <Table.Td>{job.mode ?? '—'}</Table.Td>
                  <Table.Td>
                    <Badge
                      color={
                        {
                          succeeded: 'teal',
                          failed: 'red',
                          running: 'blue',
                          cancel_requested: 'orange',
                        }[job.state] ?? 'gray'
                      }
                    >
                      {job.state === 'cancel_requested' ? 'Cancelling' : job.state}
                    </Badge>
                  </Table.Td>
                  <Table.Td>
                    {job.coverage === null ? '—' : job.coverage ? 'Complete' : 'Partial'}
                  </Table.Td>
                  <Table.Td>
                    {history ? (
                      (job.result ?? job.error ?? '—')
                    ) : (
                      <>
                        <Progress
                          value={
                            job.progress_total && job.progress_current !== null
                              ? Math.min(100, (100 * job.progress_current) / job.progress_total)
                              : 100
                          }
                          animated={!job.progress_total}
                        />
                        {job.progress_stage} {job.progress_current}
                        {job.progress_total ? ` / ${job.progress_total}` : ''}
                      </>
                    )}
                    {(job.error || !!job.errors) && (
                      <details>
                        <summary>Details{job.errors ? ` (${job.errors} errors)` : ''}</summary>
                        {job.error}
                        {job.inaccessible_paths?.map((p, i) => (
                          <div key={i}>
                            {p.path}: {p.error}
                          </div>
                        ))}
                      </details>
                    )}
                  </Table.Td>
                  <Table.Td>{duration(job, now)}</Table.Td>
                  <Table.Td>{date(job.started_at)}</Table.Td>
                  {history && <Table.Td>{date(job.finished_at)}</Table.Td>}
                  <Table.Td>
                    {job.controllable && ['failed', 'running', 'queued'].includes(job.state) && (
                      <Button
                        size="compact-xs"
                        disabled={control.isPending}
                        onClick={() => control.mutate(job)}
                      >
                        {history ? 'Retry' : 'Cancel'}
                      </Button>
                    )}
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </Table.ScrollContainer>
        {query.data?.jobs.length === 0 && <Text>No matching jobs.</Text>}
        <Group>
          <Button disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </Button>
          <Text>
            Page {page} of {pages}
          </Text>
          <Button disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next
          </Button>
        </Group>
      </Stack>
    </Card>
  );
}

export function JobsPage() {
  const [queueOpen, setQueueOpen] = useState(false);
  return (
    <Stack>
      <Title order={2}>Jobs</Title>
      <details onToggle={(e) => setQueueOpen(e.currentTarget.open)}>
        <summary>Queue controls</summary>
        {queueOpen && <Activity pane="queued" />}
      </details>
      <Activity pane="running" />
      <Activity pane="history" />
    </Stack>
  );
}
