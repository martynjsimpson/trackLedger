import { Alert, Badge, Card, Code, Group, Loader, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { useCallback } from 'react';
import { api, webVersion, type MusicMountDetail } from '../api';
import { CreditTidying } from '../components/CreditTidying';
import { useMetadataSummary } from '../components/metadataText';
import { OnlineServices } from '../components/OnlineServices';
import { StateBadge } from '../components/StateBadge';
import { PageIntro } from '../components/PageIntro';

/** A part of the page that another page can link to. */
export type SettingsSection = 'online-services' | 'credit-tidying';

/**
 * Settings and system status: the on/off choices stored by the application, then
 * what comes from the deployment, which is shown and cannot be edited here.
 */
export function SettingsPage({
  section,
  onOpenProposals,
}: {
  section?: SettingsSection;
  onOpenProposals?: () => void;
}) {
  const status = useQuery({ queryKey: ['system-status'], queryFn: api.systemStatus, refetchInterval: 10000 });
  const overview = useQuery({ queryKey: ['overview'], queryFn: api.overview });
  const backend = useQuery({ queryKey: ['backend-version'], queryFn: api.backendVersion, staleTime: 60_000 });

  const services = useMetadataSummary();
  // Stable, so the page is not pulled back here each time it refreshes.
  const scrollHere = useCallback((element: HTMLElement | null) => {
    element?.scrollIntoView?.({ block: 'start' });
  }, []);

  const mismatch =
    backend.data != null && webVersion.version !== 'dev' && backend.data.version !== webVersion.version;

  // CAT-01 asks Settings to show mount identity and informational free space.
  // The probe reports both with the status checks, so there is nothing extra
  // to fetch — it was simply never rendered.
  const mount = status.data?.checks.find((check) => check.name === 'music_mount')?.detail as
    | MusicMountDetail
    | undefined;

  return (
    <Stack gap="lg">
      <Title order={2}>Settings</Title>
      <PageIntro page="settings" />

      {mismatch && backend.data && (
        <Alert color="orange" variant="light" title="Image versions do not match">
          The web image is {webVersion.version} and the backend is {backend.data.version}. Both must be
          the same release. Set <Code>TRACKLEDGER_VERSION</Code> to one value and redeploy.
        </Alert>
      )}

      {services.error && (
        // Said once: the status card below already shows a failure both requests share.
        <Alert color="red" title="Could not load the online services">
          {services.error.message !== status.error?.message && services.error.message}
        </Alert>
      )}
      {services.isPending && <Loader aria-label="Loading online services" />}
      {services.data && (
        <Stack
          gap="xs"
          ref={section === 'online-services' ? scrollHere : undefined}
          style={{ scrollMarginTop: 72 }}
        >
          <Title order={3}>Online services</Title>
          <OnlineServices summary={services.data} />
        </Stack>
      )}

      <CreditTidying
        cardRef={section === 'credit-tidying' ? scrollHere : undefined}
        onOpenProposals={onOpenProposals}
        shownError={status.error?.message}
      />

      <Card withBorder radius="md" padding="md">
        <Text fw={600} mb="sm">
          Library
        </Text>
        {overview.error ? (
          // Said once: the status card below already shows a failure both requests share.
          <Text size="sm" c="red">
            Could not load the library.
            {overview.error.message !== status.error?.message && ` ${overview.error.message}`}
          </Text>
        ) : overview.data?.library ? (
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
              <Row label="Mount identity" value={mountIdentity(mount)} mono />
              <Row label="Access mode" value={mount?.access_mode?.replace(/_/g, '-') ?? 'unknown'} />
              <Row label="Free space" value={freeSpace(mount)} />
            </Table.Tbody>
          </Table>
        ) : (
          <Text c="dimmed" size="sm">
            No library configured. One is created by the migration task on deployment; check that
            it completed successfully.
          </Text>
        )}
        <Text size="xs" c="dimmed" mt="sm">
          These values come from your deployment settings and cannot be changed here. The
          quarantine subtree is reserved and never catalogued, even if files are placed in it by
          hand.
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
          {['Writing to, moving and renaming files (0.7)'].map((item) => (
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

/**
 * The mount's kernel identity: device number and filesystem type.
 *
 * Deliberately not the host path. That is the operator's deployment
 * configuration and does not belong in application output — but the device
 * number answers the question they actually have, which is whether this is
 * still the share they configured.
 */
function mountIdentity(mount: MusicMountDetail | undefined): string {
  if (!mount?.device) return 'unknown — not a mount point inside the container';
  return mount.filesystem ? `${mount.device} (${mount.filesystem})` : mount.device;
}

function freeSpace(mount: MusicMountDetail | undefined): string {
  if (mount?.free_bytes == null || mount.total_bytes == null) return 'unknown';
  const used = mount.total_bytes - mount.free_bytes;
  const percent = mount.total_bytes > 0 ? Math.round((used / mount.total_bytes) * 100) : 0;
  return `${bytes(mount.free_bytes)} free of ${bytes(mount.total_bytes)} (${percent}% used)`;
}

/** Decimal units, as NAS vendors and Synology's own UI report them. */
function bytes(value: number): string {
  const units = ['B', 'kB', 'MB', 'GB', 'TB', 'PB'];
  let scaled = value;
  let unit = 0;
  while (scaled >= 1000 && unit < units.length - 1) {
    scaled /= 1000;
    unit += 1;
  }
  return `${scaled.toFixed(scaled < 10 && unit > 0 ? 1 : 0)} ${units[unit]}`;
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
