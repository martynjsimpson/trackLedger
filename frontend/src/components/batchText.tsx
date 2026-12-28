import { Alert, Button, List, Stack, Text } from '@mantine/core';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api, type ActionType } from '../api';
import { TYPE_LABEL } from './proposalText';

export const count = (n: number, word: string) =>
  `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`;

export function KindCounts({ byType }: { byType: Partial<Record<ActionType, number>> }) {
  return (
    <List size="sm">
      {(Object.keys(TYPE_LABEL) as ActionType[])
        .filter((type) => (byType[type] ?? 0) > 0)
        .map((type) => (
          <List.Item key={type}>
            {TYPE_LABEL[type]}: {byType[type]?.toLocaleString()}
          </List.Item>
        ))}
    </List>
  );
}

/**
 * For a write that got no usable answer. The server may have committed, so the
 * state is read again before the action is offered a second time.
 */
export function UnknownOutcome({ error, onChecked }: { error: Error; onChecked: () => void }) {
  const client = useQueryClient();
  const check = useMutation({
    mutationFn: async () => {
      await client.fetchQuery({
        queryKey: ['batch', 'readiness'],
        queryFn: api.batchReadiness,
        staleTime: 0,
      });
    },
    onSuccess: onChecked,
  });
  return (
    <Alert color="yellow" title="The outcome is unknown">
      <Stack gap="xs" align="flex-start">
        <Text size="sm">
          No answer arrived, so this may or may not have been recorded. {error.message}
        </Text>
        {check.error && <Text size="sm">Could not check: {check.error.message}</Text>}
        <Button size="compact-sm" loading={check.isPending} onClick={() => check.mutate()}>
          Check what happened
        </Button>
      </Stack>
    </Alert>
  );
}
