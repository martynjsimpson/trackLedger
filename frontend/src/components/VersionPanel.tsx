import { Alert, Card, Group, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, webVersion } from '../api';

/**
 * Release version of each image.
 *
 * `TECHNICAL_ARCHITECTURE.md` §3.1: "Both backend and web must use the same
 * release version." The two-image publication is not atomic and Portainer
 * configures the tag by hand, so a mismatch is a realistic deployment mistake.
 * Surfacing it here turns a confusing bug report into an obvious one.
 */
export function VersionPanel() {
  const { data: backend } = useQuery({
    queryKey: ['backend-version'],
    queryFn: api.backendVersion,
    staleTime: 60_000,
  });

  const mismatch =
    backend != null && webVersion.version !== 'dev' && backend.version !== webVersion.version;

  return (
    <Card withBorder radius="md" padding="lg">
      <Title order={3} mb="md">
        Release
      </Title>

      {mismatch && (
        <Alert color="orange" variant="light" title="Image versions do not match" mb="md">
          <Text size="sm">
            The web image is {webVersion.version} and the backend image is {backend.version}. Both
            must be the same release. Set <Text span ff="monospace">TRACKLEDGER_VERSION</Text> to one
            value and redeploy the stack.
          </Text>
        </Alert>
      )}

      <Table verticalSpacing="xs" fz="sm">
        <Table.Tbody>
          <Table.Tr>
            <Table.Td>Web image</Table.Td>
            <Table.Td ff="monospace">{webVersion.version}</Table.Td>
          </Table.Tr>
          <Table.Tr>
            <Table.Td>Backend image</Table.Td>
            <Table.Td ff="monospace">{backend?.version ?? '—'}</Table.Td>
          </Table.Tr>
          {(webVersion.buildSha ?? backend?.build_sha) && (
            <Table.Tr>
              <Table.Td>Commit</Table.Td>
              <Table.Td ff="monospace">
                <Group gap="xs">
                  <Text span size="xs">
                    web {webVersion.buildSha?.slice(0, 8) ?? '—'}
                  </Text>
                  <Text span size="xs" c="dimmed">
                    backend {backend?.build_sha?.slice(0, 8) ?? '—'}
                  </Text>
                </Group>
              </Table.Td>
            </Table.Tr>
          )}
        </Table.Tbody>
      </Table>
    </Card>
  );
}
