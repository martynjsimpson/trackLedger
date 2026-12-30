import { useEffect, useRef } from 'react';
import { Alert, Button, Card, Group, List, Loader, Stack, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, wasRefused, type BatchReadiness } from '../api';
import { count, KindCounts, UnknownOutcome } from '../components/batchText';
import { OpenBatch } from '../components/OpenBatch';
import { DecisionBadge, fieldLabel, TYPE_LABEL } from '../components/proposalText';

export function BatchPage({
  onOpenProposals,
}: {
  onOpenProposals: (conflictsOnly: boolean) => void;
}) {
  const readiness = useQuery({ queryKey: ['batch', 'readiness'], queryFn: api.batchReadiness });
  const data = readiness.data;
  useRefreshAfterPlanning();

  return (
    <Stack gap="lg">
      <Stack gap={2}>
        <Title order={2}>Batch</Title>
        <Text size="sm" c="dimmed">
          Review and confirm approved changes.
        </Text>
      </Stack>
      <Alert color="blue">
        TrackLedger cannot carry out changes yet. Confirming records your decision and changes no
        files.
      </Alert>

      {readiness.isPending && (
        <Group gap="xs">
          <Loader size="sm" />
          <Text size="sm">Checking what is ready. A large library can take a while.</Text>
        </Group>
      )}
      {readiness.error && (
        <Alert color="red" title="Could not load the batch">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{readiness.error.message}</Text>
            <Button size="compact-sm" onClick={() => void readiness.refetch()}>
              Try again
            </Button>
          </Stack>
        </Alert>
      )}

      {data?.open_batch ? (
        <OpenBatch key={data.open_batch.id} batch={data.open_batch} />
      ) : (
        data && <Assemble readiness={data} onOpenProposals={onOpenProposals} />
      )}
    </Stack>
  );
}

/** Planning can end approvals, so what is ready is read again when it moves on. */
function useRefreshAfterPlanning() {
  const client = useQueryClient();
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: 5000,
    select: (data) =>
      data.jobs
        .filter((job) => job.kind === 'move_planning')
        .map((job) => `${job.job_id}:${job.state}`)
        .join(),
  });
  const seen = useRef(jobs.data);
  useEffect(() => {
    if (seen.current !== undefined && seen.current !== jobs.data) {
      void client.invalidateQueries({ queryKey: ['batch'] });
    }
    seen.current = jobs.data;
  }, [jobs.data, client]);
}

function Assemble({
  readiness,
  onOpenProposals,
}: {
  readiness: BatchReadiness;
  onOpenProposals: (conflictsOnly: boolean) => void;
}) {
  const client = useQueryClient();
  const { ready, left_out: leftOut, conflicts, can_assemble: canAssemble } = readiness;
  const empty = ready.operations === 0 && leftOut.total === 0 && conflicts.total === 0;
  // Only to tell "nothing approved" apart from "nothing simulated".
  const summary = useQuery({
    queryKey: ['proposal-summary'],
    queryFn: api.proposalSummary,
    enabled: empty,
  });
  const assemble = useMutation({
    mutationFn: api.assembleBatch,
    onSettled: () => client.invalidateQueries({ queryKey: ['batch'] }),
  });

  const goToProposals = (
    <Button size="compact-sm" variant="light" onClick={() => onOpenProposals(false)}>
      Go to Proposals
    </Button>
  );

  if (empty) {
    // Moves are planned without a simulation, so they count as something to approve.
    const unsimulated = summary.data?.last_run === null && summary.data.moves.proposed === 0;
    return (
      <Card withBorder radius="md" padding="lg">
        <Stack gap="sm" align="flex-start">
          {summary.isPending && <Loader size="sm" />}
          <Title order={4}>{unsimulated ? 'Nothing simulated yet' : 'Nothing approved yet'}</Title>
          <Text size="sm">
            {unsimulated
              ? 'Start a simulation on the Proposals page. Then approve changes there and come back.'
              : 'Approve changes on the Proposals page, then come back to put them in a batch.'}
          </Text>
          {goToProposals}
        </Stack>
      </Card>
    );
  }

  const unlisted = conflicts.total - conflicts.items.length;

  return (
    <>
      {conflicts.total > 0 && (
        <Alert
          color="orange"
          title={`${count(conflicts.total, 'conflict')} to settle before you can put together a batch`}
        >
          <Stack gap="sm" align="flex-start">
            <Text size="sm">
              Some changes you approved contradict others. Proposals involved:{' '}
              {conflicts.action_ids.length.toLocaleString()}.
            </Text>
            {conflicts.items.map((conflict) => (
              <Stack key={`${conflict.kind}:${conflict.key}`} gap={4} w="100%">
                <Text size="sm" fw={600}>
                  {conflict.message}
                </Text>
                <List size="sm" spacing={4}>
                  {conflict.competing.map((other) => (
                    <List.Item key={other.id} style={{ overflowWrap: 'anywhere' }}>
                      {TYPE_LABEL[other.type]}
                      {other.type === 'set_tag_fields' && ` (${fieldLabel(other.facet)})`}:{' '}
                      {other.target_path}{' '}
                      <DecisionBadge decision={other.decision} stale={other.status === 'stale'} />
                    </List.Item>
                  ))}
                </List>
              </Stack>
            ))}
            {unlisted > 0 && (
              <Text size="sm">{count(unlisted, 'more conflict')} not listed here.</Text>
            )}
            <Button size="compact-sm" onClick={() => onOpenProposals(true)}>
              Show approved proposals with a conflict
            </Button>
          </Stack>
        </Alert>
      )}

      <Card withBorder radius="md" padding="md">
        <Stack gap="xs" align="flex-start">
          <Title order={4}>
            Ready: {count(ready.operations, 'change')} to {count(ready.files_affected, 'file')}
          </Title>
          <KindCounts byType={ready.by_type} />
          {ready.operations === 0 && (
            <>
              <Text size="sm">
                Nothing you have approved is ready. Settle what is listed here on the Proposals
                page, then come back.
              </Text>
              {goToProposals}
            </>
          )}
        </Stack>
      </Card>

      {leftOut.total > 0 && (
        <Card withBorder radius="md" padding="md">
          <Stack gap="xs">
            <Title order={5}>Left out: {count(leftOut.total, 'approved change')}</Title>
            <List size="sm">
              {leftOut.reasons.map((reason) => (
                <List.Item key={reason.code}>
                  {reason.count.toLocaleString()}: {reason.message}
                </List.Item>
              ))}
            </List>
          </Stack>
        </Card>
      )}

      <Stack gap="xs" align="flex-start">
        {assemble.error &&
          (wasRefused(assemble.error) ? (
            <Alert color="red" title="The batch was not put together">
              <Stack gap="xs" align="flex-start">
                <Text size="sm">{assemble.error.message}</Text>
                <Button size="compact-sm" onClick={() => assemble.reset()}>
                  OK
                </Button>
              </Stack>
            </Alert>
          ) : (
            <UnknownOutcome error={assemble.error} onChecked={assemble.reset} />
          ))}
        {assemble.isPending && (
          <Text size="sm" role="status">
            Putting the batch together. This can take a minute for a large library.
          </Text>
        )}
        <Button
          loading={assemble.isPending}
          disabled={!canAssemble || assemble.isError}
          onClick={() => assemble.mutate()}
        >
          Put together a batch
        </Button>
        <Text size="xs" c="dimmed">
          This fixes the list so you can review it. You confirm it as a separate step.
        </Text>
      </Stack>
    </>
  );
}
