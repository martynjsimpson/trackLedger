import {
  Alert,
  Badge,
  Button,
  Card,
  Group,
  NativeSelect,
  Pagination,
  Progress,
  Stack,
  Table,
  Text,
  TextInput,
  Title,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { api, type JobActivity, type JobFailure } from '../api';
import { JobFailureReport } from '../components/JobFailureReport';
import { ResetFiltersButton } from '../components/ResetFiltersButton';
import { SortableHeader, useTableSort } from '../components/SortableHeader';
import { PageIntro } from '../components/PageIntro';

type Pane = 'running' | 'history' | 'queued';
const date = (value: string | null) => (value ? new Date(value).toLocaleString() : '—');

function duration(job: JobActivity, now: number) {
  if (!job.started_at) return '—';
  const end = job.finished_at ? Date.parse(job.finished_at) : now;
  const seconds = Math.max(0, Math.floor((end - Date.parse(job.started_at)) / 1000));
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes}m ${seconds % 60}s`;
  return `${Math.floor(minutes / 60)}h ${minutes % 60}m`;
}

function Activity({ pane }: { pane: Pane }) {
  const history = pane === 'history';
  const client = useQueryClient();
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState<Record<string, string>>({});
  // Held apart from the rows, which refresh and reorder underneath an open report.
  const [report, setReport] = useState<JobFailure | null>(null);
  const sorting = useTableSort({
    initial: history ? 'finished_at' : 'started_at',
    initialDescending: true,
    onSortChange: () => setPage(1),
  });
  const { sort, descending } = sorting;
  // Only the filters this pane shows can apply; a value for another pane's
  // control (Finished since is history-only, Status is absent when queued)
  // never reaches the query or counts as "filtered".
  const shown = ['task', 'mode', ...(pane === 'queued' ? [] : ['state']), ...(history ? ['since'] : []), 'coverage'];
  const value = (key: string) => (shown.includes(key) ? (filters[key] ?? '') : '');
  const filtered = shown.some((key) => !!filters[key]);
  const resetFilters = () => {
    setFilters({});
    setPage(1);
  };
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
  shown.forEach((key) => {
    if (value(key)) params.set(key, value(key));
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
  return (
    <Stack gap="sm">
      <Title order={3}>
        {history ? 'Job History' : pane === 'queued' ? 'Queued Jobs' : 'Running Jobs'}
      </Title>
      <Card withBorder radius="md">
        <Group align="end" gap="sm">
          <TextInput
            label="Task"
            placeholder="Task name"
            value={value('task')}
            onChange={(e) => filter('task', e.currentTarget.value)}
          />
          <NativeSelect
            label="Mode"
            value={value('mode')}
            onChange={(e) => filter('mode', e.currentTarget.value)}
            data={[{ value: '', label: 'All' }, 'full', 'incremental']}
          />
          {pane !== 'queued' && (
            <NativeSelect
              label="Status"
              value={value('state')}
              onChange={(e) => filter('state', e.currentTarget.value)}
              data={[
                { value: '', label: 'All' },
                ...(history
                  ? ['succeeded', 'failed', 'cancelled']
                  : [
                      { value: 'running', label: 'Running' },
                      { value: 'cancel_requested', label: 'Cancelling' },
                    ]),
              ]}
            />
          )}
          {history && (
            <TextInput
              label="Finished since"
              type="date"
              value={value('since')}
              onChange={(e) => filter('since', e.currentTarget.value)}
            />
          )}
          <NativeSelect
            label="Coverage"
            value={value('coverage')}
            onChange={(e) => filter('coverage', e.currentTarget.value)}
            data={[
              { value: '', label: 'All' },
              { value: 'true', label: 'Complete' },
              { value: 'false', label: 'Partial' },
            ]}
          />
          <ResetFiltersButton filtered={filtered} onReset={resetFilters} />
        </Group>
      </Card>
      {(query.error || control.error) && (
        <Alert color="red">{(query.error ?? control.error)?.message}</Alert>
      )}
      <Card withBorder radius="md" padding={0}>
        <Table.ScrollContainer minWidth={760}>
          <Table highlightOnHover stickyHeader>
            <Table.Thead>
              <Table.Tr>
                <SortableHeader column="kind" label="Task" sorting={sorting} />
                <SortableHeader column="mode" label="Mode" sorting={sorting} />
                <SortableHeader column="state" label="Status" sorting={sorting} />
                <SortableHeader column="coverage" label="Coverage" sorting={sorting} />
                <Table.Th>{history ? 'Result' : 'Progress'}</Table.Th>
                <SortableHeader column="duration" label={history ? 'Duration' : 'Elapsed'} sorting={sorting} />
                <SortableHeader column="started_at" label="Started" sorting={sorting} />
                {history && <SortableHeader column="finished_at" label="Finished" sorting={sorting} />}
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
                      variant="light"
                      size="sm"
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
                  <Table.Td miw={job.failure ? 240 : undefined}>
                    {job.failure ? (
                      <Stack gap={4} align="flex-start" style={{ overflowWrap: 'anywhere' }}>
                        <Text size="sm" lineClamp={3}>
                          {job.result ?? `Failed: ${job.failure.error}`}
                        </Text>
                        <Text size="xs" c="dimmed" lineClamp={2}>
                          Working on: {job.failure.working_on}
                        </Text>
                        <Text size="xs" c="dimmed" lineClamp={2}>
                          {job.failure.reached
                            ? `Got to: ${job.failure.reached}`
                            : 'Failed before reporting any progress'}
                        </Text>
                        <Button
                          variant="light"
                          size="compact-xs"
                          onClick={() => setReport(job.failure ?? null)}
                        >
                          Show details to copy
                        </Button>
                      </Stack>
                    ) : history ? (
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
                    {((job.error && !job.failure) || !!job.errors) && (
                      <details>
                        <summary>Details{job.errors ? ` (${job.errors} errors)` : ''}</summary>
                        {!job.failure && job.error}
                        {job.inaccessible_paths?.map((p, i) => (
                          <div key={i}>
                            {p.path}: {p.error}
                          </div>
                        ))}
                      </details>
                    )}
                  </Table.Td>
                  <Table.Td style={{ whiteSpace: 'nowrap', fontVariantNumeric: 'tabular-nums' }}>
                    {duration(job, now)}
                  </Table.Td>
                  <Table.Td>{date(job.started_at)}</Table.Td>
                  {history && <Table.Td>{date(job.finished_at)}</Table.Td>}
                  <Table.Td>
                    {job.controllable && ['failed', 'running', 'queued'].includes(job.state) && (
                      <Button
                        variant="light"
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
        {query.data?.jobs.length === 0 && (
          <Text p="lg" c="dimmed" ta="center" size="sm">
            No matching jobs.
          </Text>
        )}
      </Card>
      <JobFailureReport failure={report} onClose={() => setReport(null)} />
      {pages > 1 && (
        <Group justify="center">
          <Pagination
            value={page}
            onChange={setPage}
            total={pages}
            siblings={1}
            getControlProps={(control) => ({ 'aria-label': control })}
          />
        </Group>
      )}
    </Stack>
  );
}

export function JobsPage() {
  const [queueOpen, setQueueOpen] = useState(false);
  return (
    <Stack>
      <Title order={2}>Jobs</Title>
      <PageIntro page="jobs" />
      <details onToggle={(e) => setQueueOpen(e.currentTarget.open)}>
        <summary>Queue controls</summary>
        {queueOpen && <Activity pane="queued" />}
      </details>
      <Activity pane="running" />
      <Activity pane="history" />
    </Stack>
  );
}
