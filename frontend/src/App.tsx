import {
  ActionIcon,
  Alert,
  Anchor,
  Container,
  Group,
  List,
  Stack,
  Text,
  Title,
  useMantineColorScheme,
} from '@mantine/core';
import { JobPanel } from './components/JobPanel';
import { StatusPanel } from './components/StatusPanel';
import { VersionPanel } from './components/VersionPanel';

export function App() {
  const { colorScheme, toggleColorScheme } = useMantineColorScheme();

  return (
    <Container size="md" py="xl">
      <Stack gap="xl">
        <Group justify="space-between" align="flex-start" wrap="nowrap">
          <Stack gap={4}>
            <Title order={1}>TrackLedger</Title>
            <Text c="dimmed">Self-hosted music library reconciliation</Text>
          </Stack>
          <ActionIcon
            variant="default"
            size="lg"
            onClick={toggleColorScheme}
            aria-label={`Switch to ${colorScheme === 'dark' ? 'light' : 'dark'} theme`}
          >
            <span aria-hidden="true">{colorScheme === 'dark' ? '☀' : '☾'}</span>
          </ActionIcon>
        </Group>

        <Alert color="blue" variant="light" title="Coming soon">
          <Stack gap="xs">
            <Text size="sm">
              This release is a <strong>deployment proof</strong>. It verifies that the whole stack
              builds, publishes, deploys and communicates correctly — so that later releases are
              built on a pipeline already known to work.
            </Text>
            <Text size="sm" fw={500}>
              It deliberately does no music processing at all.
            </Text>
            <Text size="sm">Not yet implemented:</Text>
            <List size="sm" spacing={2}>
              <List.Item>Library scanning and cataloguing</List.Item>
              <List.Item>Tag reading or writing</List.Item>
              <List.Item>Duplicate detection and audio fingerprinting</List.Item>
              <List.Item>Metadata providers and artwork retrieval</List.Item>
              <List.Item>File organisation, and any filesystem write capability</List.Item>
              <List.Item>Authentication</List.Item>
            </List>
            <Text size="sm" c="dimmed">
              Your music library is mounted read-only, and no container in this release can write to
              it.
            </Text>
          </Stack>
        </Alert>

        <StatusPanel />
        <JobPanel />
        <VersionPanel />

        <Text size="xs" c="dimmed" ta="center">
          TrackLedger ·{' '}
          <Anchor href="https://github.com/martynjsimpson/trackLedger" size="xs">
            github.com/martynjsimpson/trackLedger
          </Anchor>{' '}
          · Apache-2.0
        </Text>
      </Stack>
    </Container>
  );
}
