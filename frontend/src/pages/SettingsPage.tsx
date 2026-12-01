import { Alert, Badge, Card, Code, Group, Loader, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, webVersion } from '../api';
import { StateBadge } from '../components/StateBadge';

/**
 * Settings and system status.
 *
 * Read-only in release 0.2: configuration comes from the deployment's
 * environment, so showing an editable form here would be a lie. What it does
 * show is the live connectivity report, which is where an operator looks when
 * something is wrong.
 */
export function SettingsPage() {
  const status = useQuery({ queryKey: ['system-status'], queryFn: api.systemStatus, refetchInterval: 10000 });
  const overview = useQuery({ queryKey: ['overview'], queryFn: api.overview });
  const backend = useQuery({ queryKey: ['backend-version'], queryFn: api.backendVersion, staleTime: 60_000 });

  const mismatch =
    backend.data != null && webVersion.version !== 'dev' && backend.data.version !== webVersion.version;

  return (
    <Stack gap="lg">
      <Title order={2}>Settings</Title>

      {mismatch && backend.data && (
        <Alert color="orange" variant="light" title="Image versions do not match">
          The web image is {webVersion.version} and the backend is {backend.data.version}. Both must be
          the same release. Set <Code>TRACKLEDGER_VERSION</Code> to one value and redeploy.
        </Alert>
      )}

      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb="sm">
          Library
        </Text>
        {overview.data?.library ? (
          <Table fz="sm">
            <Table.Tbody>
              <Row label="Name" value={overview.data.library.name} />
              <Row label="Root path (in container)" value={overview.data.library.root_path} mono />
              <Row label="Quarantine subtree" value={overview.data.library.quarantine_path} mono />
              <Row
                label="Excluded directories"
                value={overview.data.library.exclusions.join(', ') || 'none'}
                mono
              />
            </Table.Tbody>
          </Table>
        ) : (
          <Text c="dimmed" size="sm">
            No library configured. One is created by the migration task on deployment; check that
            it completed successfully.
          </Text>
        )}
        <Text size="xs" c="dimmed" mt="sm">
          Configuration comes from the deployment&apos;s environment variables, so there is nothing
          to edit here. The quarantine subtree is reserved and never catalogued, even if files are
          placed in it by hand.
        </Text>
      </Card>

      <Card withBorder radius="md" padding="md">
        <Group justify="space-between" mb="sm">
          <Group gap="sm">
            <Text fw={600}>System status</Text>
            {status.data && <StateBadge state={status.data.state} />}
          </Group>
          {status.isFetching && <Loader size="xs" />}
        </Group>

        {status.error && (
          <Alert color="red" variant="light">
            {status.error instanceof Error ? status.error.message : 'Could not reach the API'}
          </Alert>
        )}

        {status.data && (
          <Table fz="sm" verticalSpacing="xs">
            <Table.Tbody>
              {status.data.checks.map((check) => (
                <Table.Tr key={check.name}>
                  <Table.Td w={170}>{check.name.replace(/_/g, ' ')}</Table.Td>
                  <Table.Td w={110}>
                    <StateBadge state={check.state} />
                  </Table.Td>
                  <Table.Td>
                    <Text size="sm">{check.summary}</Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        )}
      </Card>

      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb="sm">
          Release
        </Text>
        <Table fz="sm">
          <Table.Tbody>
            <Row label="Web image" value={webVersion.version} mono />
            <Row label="Backend image" value={backend.data?.version ?? '—'} mono />
          </Table.Tbody>
        </Table>
      </Card>

      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb="xs">
          Not in this release
        </Text>
        <Group gap="xs">
          {[
            'Duplicate detection (0.3)',
            'Policy simulation (0.4)',
            'Metadata providers (0.5)',
            'Artwork retrieval, BPM and key (0.6)',
            'Writing to files (0.7)',
          ].map((item) => (
            <Badge key={item} variant="default" size="sm">
              {item}
            </Badge>
          ))}
        </Group>
        <Text size="xs" c="dimmed" mt="sm">
          Your music library is mounted read-only. No container in this release can write to it.
        </Text>
      </Card>
    </Stack>
  );
}

function Row({ label, value, mono }: { label: string; value: string; mono?: boolean }) {
  return (
    <Table.Tr>
      <Table.Td w={200} c="dimmed">
        {label}
      </Table.Td>
      <Table.Td>
        <Text size="sm" ff={mono ? 'monospace' : undefined} fz={mono ? 'xs' : 'sm'}>
          {value}
        </Text>
      </Table.Td>
    </Table.Tr>
  );
}
