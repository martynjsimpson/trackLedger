import { useState, type Ref } from 'react';
import { Alert, Button, Card, Group, Stack, Switch, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type CreditFormat } from '../api';

/** Whether simulations tidy featured artists and version labels. */
export function CreditTidying({
  onOpenProposals,
  cardRef,
  shownError,
}: {
  onOpenProposals?: () => void;
  cardRef?: Ref<HTMLDivElement>;
  /** A failure the page already shows, so it is not repeated here. */
  shownError?: string;
}) {
  const client = useQueryClient();
  const { data, error } = useQuery({ queryKey: ['credit-format'], queryFn: api.creditFormat });
  const [confirming, setConfirming] = useState(false);
  const save = useMutation({
    mutationFn: ({ mode, version }: { mode: CreditFormat['mode']; version: number }) =>
      api.saveCreditFormat(mode, version),
    // A refusal means it changed elsewhere, so both outcomes reload.
    onSettled: () => {
      setConfirming(false);
      return Promise.all(
        ['credit-format', 'proposal-summary', 'proposals', 'projection', 'metadata-problem-summary']
          .map((key) => client.invalidateQueries({ queryKey: [key] })),
      );
    },
  });
  if (error) {
    return (
      <Alert color="red" title="Could not load credit tidying">
        {error.message !== shownError && error.message}
      </Alert>
    );
  }
  if (!data) return null;
  const change = (on: boolean) =>
    save.mutate({ mode: on ? 'feat_in_title' : 'keep', version: data.version });
  const resting = data.approvals_resting;

  return (
    <Card
      ref={cardRef}
      withBorder
      radius="md"
      padding="md"
      role="group"
      aria-label="Credit tidying"
      style={{ scrollMarginTop: 72 }}
    >
      <Stack gap="xs" align="flex-start">
        <Group gap="sm">
          <Title order={4}>Credit tidying</Title>
          <Text size="sm" c="dimmed">
            {data.mode === 'feat_in_title' ? 'On' : 'Off'}
          </Text>
        </Group>
        <Switch
          label="Put featured artists in the title as (feat. Name), then the version in parentheses."
          checked={data.mode === 'feat_in_title'}
          disabled={save.isPending || confirming}
          onChange={(event) => {
            const on = event.currentTarget.checked;
            save.reset();
            if (!on && resting > 0) setConfirming(true);
            else change(on);
          }}
        />
        {confirming && (
          <Alert color="yellow">
            <Stack gap="xs" align="flex-start">
              <Text size="sm">
                {resting === 1
                  ? '1 approval of these changes will stop counting.'
                  : `${resting.toLocaleString()} approvals of these changes will stop counting.`}
              </Text>
              <Group gap="xs">
                <Button size="compact-sm" loading={save.isPending} onClick={() => change(false)}>
                  Turn off
                </Button>
                <Button size="compact-sm" variant="default" onClick={() => setConfirming(false)}>
                  Cancel
                </Button>
              </Group>
            </Stack>
          </Alert>
        )}
        {save.error && <Alert color="red">{save.error.message}</Alert>}
        {save.isSuccess && (
          <Group gap="xs">
            <Text size="sm">Simulate to update the proposals.</Text>
            {onOpenProposals && (
              <Button size="compact-sm" variant="light" onClick={onOpenProposals}>
                Go to Proposals
              </Button>
            )}
          </Group>
        )}
      </Stack>
    </Card>
  );
}
