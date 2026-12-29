import { Card, Group, Stack, Text, Tooltip } from '@mantine/core';
import type { Metric } from '../api';

/**
 * One Overview number.
 *
 * The states are the point. `not_analysed` and `unavailable` must look
 * obviously different from a measured zero, because "0 problems" and "not
 * looked yet" lead to opposite decisions. CAT-08 requires the distinction and
 * it is easy to lose by rendering `count ?? 0`.
 */
export function MetricCard({
  metric,
  onOpen,
  opens = 'View these files',
}: {
  metric: Metric;
  onOpen?: (filter: string) => void;
  /** What opening it shows, for a count that is not of files. */
  opens?: string;
}) {
  const { filter } = metric;
  const open =
    onOpen && filter !== null && metric.state === 'ok' && (metric.count ?? 0) > 0
      ? () => onOpen(filter)
      : null;

  const body = () => {
    switch (metric.state) {
      case 'ok':
        return (
          <Text fz={32} fw={700} lh={1}>
            {metric.count?.toLocaleString() ?? '—'}
          </Text>
        );
      case 'in_progress':
        return (
          <Text fz="sm" c="blue">
            Scanning…
          </Text>
        );
      case 'not_analysed':
        return (
          <Text fz="sm" c="dimmed">
            Not analysed
          </Text>
        );
      case 'unavailable':
        return (
          <Text fz="sm" c="dimmed">
            Not in this release
          </Text>
        );
    }
  };

  return (
    <Tooltip label={metric.detail} disabled={!metric.detail} multiline w={240} withArrow>
      <Card
        withBorder
        radius="md"
        padding="md"
        // A real button, so a count that opens a list can be reached and opened by keyboard.
        {...(open && {
          component: 'button' as const,
          type: 'button' as const,
          onClick: open,
          className: 'mantine-focus-auto',
          style: { cursor: 'pointer', textAlign: 'left', font: 'inherit', color: 'inherit' },
        })}
      >
        <Stack gap={6}>
          <Group justify="space-between" wrap="nowrap" gap="xs">
            <Text size="xs" c="dimmed" tt="uppercase" fw={600} lh={1.2}>
              {metric.label}
            </Text>
          </Group>
          {body()}
          {open && (
            <Text size="xs" c="indigo">
              {opens} →
            </Text>
          )}
        </Stack>
      </Card>
    </Tooltip>
  );
}
