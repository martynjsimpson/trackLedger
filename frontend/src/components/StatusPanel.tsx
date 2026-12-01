import { Alert, Card, Code, Group, Loader, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, type StatusCheck } from '../api';
import { StateBadge } from './StateBadge';

/**
 * Live system connectivity.
 *
 * Every row reflects a check the backend ran for this request. Nothing here is
 * hard-coded, and a check the backend could not perform renders as "Unknown"
 * rather than quietly passing.
 */

const CHECK_LABELS: Record<string, string> = {
  database: 'PostgreSQL',
  migrations: 'Database migrations',
  workers: 'Background workers',
  installation: 'Persistent data',
  assets_storage: 'Application storage',
  music_mount: 'Music library mount',
};

/**
 * Render an unknown JSON value as text, or null if there is nothing to show.
 *
 * The detail payloads are `Record<string, unknown>` because the backend owns
 * their shape. Blindly calling String() on them yields "[object Object]" for
 * anything structured, so narrow first and fall back to JSON.
 */
function asText(value: unknown): string | null {
  if (value === null || value === undefined || value === '') return null;
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return JSON.stringify(value);
}

function detailLines(check: StatusCheck): string[] {
  const d = check.detail;
  const lines: string[] = [];
  const push = (label: string, value: unknown) => {
    const text = asText(value);
    if (text !== null) lines.push(`${label}: ${text}`);
  };

  switch (check.name) {
    case 'database':
      push('Server', d.server_version);
      push('Latency', asText(d.latency_ms) === null ? null : `${asText(d.latency_ms) ?? ''} ms`);
      push('Connection', d.url);
      break;
    case 'migrations':
      push('Revision', d.current_revision);
      push('Expected', d.expected_revision);
      break;
    case 'workers': {
      const pools = d.pools as Record<string, Record<string, unknown>> | undefined;
      if (pools) {
        for (const [pool, info] of Object.entries(pools)) {
          const age = asText(info.youngest_age_seconds);
          const live = asText(info.live) ?? '0';
          const stale = asText(info.stale) ?? '0';
          lines.push(
            `${pool}: ${live} live, ${stale} stale` +
              (age === null ? '' : ` (last seen ${age}s ago)`),
          );
        }
      }
      break;
    }
    case 'installation':
      push('Installation ID', d.installation_id);
      push('First seen', d.first_seen_at);
      break;
    case 'assets_storage':
      push('Path', d.path);
      push('Readable by API', d.api_readable);
      push(
        'Writable by worker',
        (d.worker_probe as Record<string, unknown> | null)?.writable,
      );
      break;
    case 'music_mount':
      push('Path', d.path);
      push('Access mode', d.access_mode);
      push('Required', d.required_access_mode);
      push('Mount options', d.mount_options);
      push('Entries', d.entry_count);
      break;
  }
  return lines;
}

export function StatusPanel() {
  const { data, error, isPending, isFetching } = useQuery({
    queryKey: ['system-status'],
    queryFn: api.systemStatus,
    // Polled rather than pushed: §10 specifies polling first, SSE optional.
    refetchInterval: 5000,
    // Back off when the tab is hidden, so an open dashboard does not poll a NAS
    // all night for nobody's benefit.
    refetchIntervalInBackground: false,
    retry: 1,
  });

  if (isPending) {
    return (
      <Card withBorder radius="md" padding="lg">
        <Group gap="sm">
          <Loader size="sm" />
          <Text>Checking system status…</Text>
        </Group>
      </Card>
    );
  }

  if (error || !data) {
    return (
      <Alert color="red" title="Cannot reach the TrackLedger API" variant="light">
        <Stack gap="xs">
          <Text size="sm">
            The page loaded, so the web container is serving. The API behind it did not respond.
          </Text>
          <Text size="sm" c="dimmed">
            {error instanceof Error ? error.message : 'Unknown error'}
          </Text>
          <Text size="sm">
            Check that the <Code>api</Code> service is running and that the web container can reach
            it on the internal network.
          </Text>
        </Stack>
      </Alert>
    );
  }

  return (
    <Card withBorder radius="md" padding="lg">
      <Group justify="space-between" mb="md" wrap="nowrap">
        <Group gap="sm">
          <Title order={3}>System status</Title>
          <StateBadge state={data.state} />
        </Group>
        {isFetching && <Loader size="xs" aria-label="Refreshing" />}
      </Group>

      <Table verticalSpacing="sm" highlightOnHover>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Component</Table.Th>
            <Table.Th>State</Table.Th>
            <Table.Th>Detail</Table.Th>
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {data.checks.map((check) => (
            <Table.Tr key={check.name}>
              <Table.Td>
                <Text fw={500}>{CHECK_LABELS[check.name] ?? check.name}</Text>
              </Table.Td>
              <Table.Td>
                <StateBadge state={check.state} />
              </Table.Td>
              <Table.Td>
                <Text size="sm">{check.summary}</Text>
                {detailLines(check).map((line) => (
                  <Text key={line} size="xs" c="dimmed" ff="monospace">
                    {line}
                  </Text>
                ))}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Card>
  );
}
