import { useEffect, useState } from 'react';
import { Alert, Button, Card, Checkbox, Group, List, Loader, Stack, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError, isTerminal, wasRefused, type MovePlanCheck } from '../api';
import { count } from './batchText';
import { WRAP } from './NamingPaths';

/** Turns the preview into moves to approve. The planning itself is a job (ADR-0052). */
export function PlanMoves({
  previewId,
  search,
  savedVersion,
  onOpenProposals,
}: {
  previewId: string;
  search: string;
  savedVersion: number;
  onOpenProposals: () => void;
}) {
  const client = useQueryClient();
  const [followed, setFollowed] = useState<string | null>(null);
  // Asked of the job list rather than remembered, so a reload picks a running one up.
  const running = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: 2000,
    select: (data) =>
      data.jobs.find((job) => job.kind === 'move_planning' && !isTerminal(job.state))?.job_id ?? null,
  });
  if (running.data && running.data !== followed) setFollowed(running.data);

  const job = useQuery({
    queryKey: ['job', followed],
    queryFn: () => api.job(followed ?? ''),
    enabled: followed !== null,
    refetchInterval: (query) =>
      query.state.data && isTerminal(query.state.data.state) ? false : 1000,
  });
  const finished = job.data && isTerminal(job.data.state) ? job.data : null;
  const busy = followed !== null && !finished;

  // Planning changes proposals, approvals and counts, wherever they are shown.
  const finishedId = finished?.job_id;
  useEffect(() => {
    if (finishedId) void client.invalidateQueries();
  }, [finishedId, client]);

  const detail = finished?.events.find((event) => event.event === 'succeeded')?.detail;

  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="sm" align="flex-start">
        <Title order={4}>Plan moves</Title>
        <Text size="sm">
          Turns this preview into moves for you to approve. Planning approves nothing and moves
          nothing.
        </Text>
        {search && (
          <Text size="sm" style={WRAP}>
            Only tracks matching &quot;{search}&quot;.
          </Text>
        )}

        {/* Keyed so a check never outlives what it was a check of. */}
        <Check
          key={JSON.stringify([previewId, savedVersion, search, followed])}
          previewId={previewId}
          search={search}
          busy={busy}
          onStarted={(jobId) => {
            setFollowed(jobId);
            void client.invalidateQueries({ queryKey: ['jobs'] });
          }}
        />

        {busy && (
          <Group gap="xs" role="status">
            <Loader size="sm" />
            <Text size="sm">Planning moves. This can take a minute.</Text>
          </Group>
        )}
        {job.error && (
          <Alert color="red" title="Could not follow the planning job">
            {job.error.message} See Jobs for how it ended.
          </Alert>
        )}
        {finished?.state === 'succeeded' && (
          <Alert color="teal">
            <Stack gap="xs" align="flex-start">
              <Text size="sm">
                {/* A move planned again keeps the decision it already had. */}
                {detail?.planned === 0
                  ? `${count(Number(detail.ended ?? 0), 'earlier move')} ended.`
                  : `${count(Number(detail?.planned ?? 0), 'move')} planned.${detail?.kept ? '' : ' None is approved yet.'}`}
              </Text>
              <Button size="compact-sm" onClick={onOpenProposals}>
                Go to Proposals
              </Button>
            </Stack>
          </Alert>
        )}
        {finished && finished.state !== 'succeeded' && (
          <Alert color="red" title="No moves were planned">
            {finished.error ?? 'The job was cancelled.'}
          </Alert>
        )}
      </Stack>
    </Card>
  );
}

function Check({
  previewId,
  search,
  busy,
  onStarted,
}: {
  previewId: string;
  search: string;
  busy: boolean;
  onStarted: (jobId: string) => void;
}) {
  const client = useQueryClient();
  const [agreed, setAgreed] = useState(false);
  // A refusal often means the preview has fallen behind; reading it again says how.
  const reread = () => void client.invalidateQueries({ queryKey: ['naming-preview'] });
  const check = useMutation({
    mutationFn: () => api.movePlanCheck(previewId, search),
    onError: reread,
  });
  const plan = useMutation({
    mutationFn: (found: MovePlanCheck) =>
      api.planMoves(previewId, {
        search,
        expected_count: found.moves,
        expected_left: found.left.total,
      }),
    onSuccess: (result) => onStarted(result.job_id),
    onError: () => {
      reread();
      void client.invalidateQueries({ queryKey: ['jobs'] });
    },
  });
  const found = check.data;
  const left = found?.left.total ?? 0;

  return (
    <>
      <Button
        variant="light"
        loading={check.isPending}
        disabled={busy || plan.isPending}
        onClick={() => {
          plan.reset();
          setAgreed(false);
          check.mutate();
        }}
      >
        Check what can move
      </Button>
      {check.error && (
        <Alert color="red" title="Could not check what can move">
          {check.error instanceof ApiError && check.error.status === 404
            ? 'This preview has been replaced. Check the newest one.'
            : check.error.message}
        </Alert>
      )}
      {found && !check.isPending && (
        <Stack gap="sm" align="flex-start" w="100%">
          <Text size="sm" fw={600}>
            {count(found.moves, 'file')} can move.
          </Text>
          {found.problems.map((problem) => (
            <Alert key={problem.code} color="yellow">
              {problem.message}
            </Alert>
          ))}
          {left > 0 && <Left left={found.left} />}
          {found.will_end > 0 && (
            <Text size="sm">
              {count(found.will_end, 'earlier move')} would end,{' '}
              {found.approvals_ending.toLocaleString()} of them approved.
            </Text>
          )}
          {left > 0 && (
            <Checkbox
              checked={agreed}
              onChange={(event) => setAgreed(event.currentTarget.checked)}
              label={
                left === 1
                  ? 'Leave this 1 file where it is'
                  : `Leave these ${left.toLocaleString()} files where they are`
              }
            />
          )}
          <Button
            loading={plan.isPending}
            disabled={
              busy ||
              (found.moves === 0 && found.will_end === 0) ||
              found.problems.length > 0 ||
              (left > 0 && !agreed)
            }
            onClick={() => plan.mutate(found)}
          >
            {found.moves === 0 && found.will_end > 0
              ? `End ${count(found.will_end, 'earlier move')}`
              : `Plan ${count(found.moves, 'move')}`}
          </Button>
        </Stack>
      )}
      {plan.error && (
        <Alert color="red" title={wasRefused(plan.error) ? 'No moves were planned' : 'No answer'}>
          {wasRefused(plan.error)
            ? plan.error.message
            : 'No answer came back. Planning may have started, so look in Jobs before trying again.'}
        </Alert>
      )}
    </>
  );
}

function Left({ left }: { left: MovePlanCheck['left'] }) {
  const files = left.files.slice(0, 50);
  return (
    <Stack gap="xs" w="100%">
      <Text size="sm" fw={600}>
        {count(left.total, 'file')} would stay where {left.total === 1 ? 'it is' : 'they are'}
      </Text>
      <List size="sm">
        {left.reasons.map((reason) => (
          <List.Item key={reason.code}>
            {reason.count.toLocaleString()}: {reason.message}
          </List.Item>
        ))}
      </List>
      <List size="xs" spacing={6}>
        {files.map((file) => (
          <List.Item key={file.file_id} style={WRAP}>
            <Text size="xs" style={WRAP}>
              {file.current_path}
            </Text>
            {file.projected_path && (
              <Text size="xs" c="dimmed" style={WRAP}>
                Would be: {file.projected_path}
              </Text>
            )}
            <Text size="xs">{file.message}</Text>
            {file.in_the_way && (
              <Text size="xs" style={WRAP}>
                In the way: {file.in_the_way}
              </Text>
            )}
          </List.Item>
        ))}
      </List>
      {left.total > files.length && (
        <Text size="xs" c="dimmed">
          And {(left.total - files.length).toLocaleString()} more.
        </Text>
      )}
    </Stack>
  );
}
