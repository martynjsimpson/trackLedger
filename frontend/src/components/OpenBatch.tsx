import { useState } from 'react';
import { Alert, Button, Card, Group, List, Loader, Modal, Stack, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError, wasRefused, type Batch, type BatchReadiness, type CodeCount } from '../api';
import { BatchContents, Pages } from './BatchContents';
import { count, KindCounts, UnknownOutcome } from './batchText';
import { TYPE_LABEL } from './proposalText';

type Close = 'discard' | 'withdraw';

/** The one open batch: a draft to confirm, or a confirmed one to read or withdraw. */
export function OpenBatch({ batch }: { batch: Batch }) {
  const client = useQueryClient();
  const draft = batch.state === 'draft';
  const [page, setPage] = useState(1);
  const [asking, setAsking] = useState<'confirm' | Close | null>(null);
  const check = useQuery({
    queryKey: ['batch', 'changes', batch.id, page],
    queryFn: () => api.batchChanges(batch.id, page),
  });

  const reload = () => client.invalidateQueries({ queryKey: ['batch'] });
  const show = (open: Batch | null) =>
    client.setQueryData<BatchReadiness>(['batch', 'readiness'], (old) =>
      old ? { ...old, open_batch: open } : old,
    );
  const confirm = useMutation({
    mutationFn: () => api.confirmBatch(batch.id, batch.manifest_hash),
    onSuccess: show,
    onSettled: () => {
      setAsking(null);
      void reload();
    },
  });
  const close = useMutation({
    mutationFn: (how: Close) =>
      how === 'discard' ? api.discardBatch(batch.id) : api.withdrawBatch(batch.id),
    onSuccess: () => show(null),
    onSettled: () => {
      setAsking(null);
      void reload();
    },
  });

  const changes = check.data;
  // A check still in flight may be about to overturn the cached answer.
  const holds = changes?.still_matches === true && !check.isFetching && !check.error;
  // A lost confirmation that the re-read shows as recorded has nothing left to say.
  const failure = (draft ? confirm.error : null) ?? close.error;
  // Closed or removed elsewhere: the readiness read is what says so.
  const gone =
    check.error instanceof ApiError &&
    (check.error.status === 404 || check.error.batch?.code === 'batch_closed');
  const reasons = confirm.error instanceof ApiError ? confirm.error.batch?.changes?.reasons : null;
  const size = `${count(batch.operation_count, 'change')} to ${count(batch.files_affected, 'file')}`;
  const reset = () => {
    confirm.reset();
    close.reset();
  };

  return (
    <Stack gap="md">
      <Card withBorder radius="md" padding="md">
        <Stack gap="xs" align="flex-start">
          <Title order={4}>
            {draft
              ? `Draft batch, put together ${new Date(batch.created_at).toLocaleString()}`
              : 'Confirmed batch'}
          </Title>
          {!draft && batch.confirmed_at && (
            <Text size="sm" fw={600}>
              Confirmed by {batch.confirmed_by} on{' '}
              {new Date(batch.confirmed_at).toLocaleString()}. Nothing has been carried out.
            </Text>
          )}
          <Text size="sm">{size}</Text>
          <KindCounts byType={batch.by_type} />
          <Text size="sm">
            {batch.dependency_count === 0
              ? 'No change here depends on another.'
              : `${count(batch.dependency_count, 'dependency link')}, where one change must come after another. See “After” under Operations.`}
          </Text>
        </Stack>
      </Card>

      {check.isPending && (
        <Group gap="xs">
          <Loader size="sm" />
          <Text size="sm">Checking that this still holds</Text>
        </Group>
      )}
      {check.error && (
        <Alert color="red" title="Could not check this batch">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{check.error.message}</Text>
            {draft && !gone && <Text size="sm">You can confirm once the check works.</Text>}
            <Button size="compact-sm" onClick={() => void (gone ? reload() : check.refetch())}>
              {gone ? 'Load the batch again' : 'Check again'}
            </Button>
          </Stack>
        </Alert>
      )}
      {changes && (
        <Text size="sm">
          Files are checked against the last scan
          {changes.last_scan_at && `, on ${new Date(changes.last_scan_at).toLocaleString()}`}. A
          change since then is not seen.
        </Text>
      )}
      {changes?.still_matches && <Text size="sm">Everything here still holds.</Text>}
      {changes && !changes.still_matches && (
        <Alert color="yellow" title={`No longer holds: ${count(changes.total, 'change')}`}>
          <Stack gap="xs">
            <Text size="sm">
              {draft
                ? 'You cannot confirm this batch. Discard it and put together a new one.'
                : 'This batch no longer matches your library or decisions. Withdraw it and put together a new one.'}
            </Text>
            <Reasons rows={changes.reasons} />
            {changes.items.map((item) => (
              <Stack key={item.position} gap={0}>
                <Text size="sm" style={{ overflowWrap: 'anywhere' }}>
                  Change {item.position}, {TYPE_LABEL[item.type]}: {item.target_path}
                </Text>
                <Text size="xs">{item.message}</Text>
              </Stack>
            ))}
            <Pages pages={changes.pages} page={page} onChange={setPage} />
          </Stack>
        </Alert>
      )}
      {!!changes?.approved_since && (
        <Text size="sm">
          You have approved {count(changes.approved_since, 'more change')} since.{' '}
          {changes.approved_since === 1 ? 'It is' : 'They are'} not in this batch.
        </Text>
      )}

      {failure &&
        (wasRefused(failure) ? (
          <Alert color="red" title={confirm.error ? 'Not confirmed' : 'The batch was not closed'}>
            <Stack gap="xs" align="flex-start">
              <Text size="sm">{failure.message}</Text>
              {reasons && <Reasons rows={reasons} />}
              <Button
                size="compact-sm"
                onClick={() => {
                  reset();
                  void reload();
                }}
              >
                Load the batch again
              </Button>
            </Stack>
          </Alert>
        ) : (
          <UnknownOutcome error={failure} onChecked={reset} />
        ))}

      <BatchContents batch={batch} />

      <Stack gap="xs" align="flex-start">
        {draft ? (
          <>
            <Text size="sm">
              Approving was your yes to each change. Confirming is your yes to this exact list.
            </Text>
            <Group gap="sm">
              <Button disabled={!holds || failure !== null} onClick={() => setAsking('confirm')}>
                Confirm batch
              </Button>
              <Button
                variant="default"
                disabled={failure !== null}
                onClick={() => setAsking('discard')}
              >
                Discard
              </Button>
            </Group>
          </>
        ) : (
          <Button
            variant="default"
            disabled={failure !== null}
            onClick={() => setAsking('withdraw')}
          >
            Withdraw confirmation
          </Button>
        )}
      </Stack>

      <Modal
        opened={draft && asking === 'confirm'}
        onClose={() => setAsking(null)}
        title="Confirm batch"
      >
        <Stack gap="sm">
          <Text size="sm" fw={600}>
            {size}
          </Text>
          <KindCounts byType={batch.by_type} />
          <Text size="sm">Batch fingerprint: {batch.manifest_hash.slice(0, 12)}</Text>
          <Text size="sm">
            This confirms the batch as you see it. It does not start anything, and nothing will
            start by itself.
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setAsking(null)}>
              Cancel
            </Button>
            <Button loading={confirm.isPending} disabled={!holds} onClick={() => confirm.mutate()}>
              Confirm batch
            </Button>
          </Group>
        </Stack>
      </Modal>
      <Modal
        opened={asking === 'discard' || asking === 'withdraw'}
        onClose={() => setAsking(null)}
        title={draft ? 'Discard batch' : 'Withdraw confirmation'}
      >
        <Stack gap="sm">
          <Text size="sm">
            {draft
              ? 'Your approvals are kept.'
              : 'Your approvals are kept. The batch is closed and cannot be confirmed again.'}
          </Text>
          <Group justify="flex-end">
            <Button variant="default" onClick={() => setAsking(null)}>
              Cancel
            </Button>
            <Button
              color="red"
              loading={close.isPending}
              onClick={() => close.mutate(draft ? 'discard' : 'withdraw')}
            >
              {draft ? 'Discard batch' : 'Withdraw confirmation'}
            </Button>
          </Group>
        </Stack>
      </Modal>
    </Stack>
  );
}

function Reasons({ rows }: { rows: CodeCount[] }) {
  return (
    <List size="sm">
      {rows.map((row) => (
        <List.Item key={row.code}>
          {row.count.toLocaleString()}: {row.message}
        </List.Item>
      ))}
    </List>
  );
}
