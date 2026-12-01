import { Alert, Badge, Code, Drawer, Group, Image, Loader, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';

/**
 * Everything observed about one file.
 *
 * Shows the raw frames as well as the typed fields, because CAT-03 keeps both
 * and the raw capture is the authoritative one. A custom frame a DJ added
 * twenty years ago should be visible here, not quietly absent.
 */
export function FileDetailDrawer({
  fileId,
  onClose,
}: {
  fileId: string | null;
  onClose: () => void;
}) {
  const { data, isPending, error } = useQuery({
    queryKey: ['file', fileId],
    queryFn: () => api.file(fileId as string),
    enabled: fileId !== null,
  });

  return (
    <Drawer opened={fileId !== null} onClose={onClose} position="right" size="lg" title="File detail">
      {isPending && fileId !== null && <Loader />}
      {error && (
        <Alert color="red" variant="light">
          {error instanceof Error ? error.message : 'Could not load this file'}
        </Alert>
      )}
      {data && (
        <Stack gap="lg">
          <Stack gap={4}>
            <Title order={4}>{data.title ?? data.path.split('/').pop()}</Title>
            <Text size="xs" c="dimmed" ff="monospace">
              {data.path}
            </Text>
          </Stack>

          {data.parse_status !== 'ok' && data.parse_status !== null && (
            <Alert color="red" variant="light" title={`Parse status: ${data.parse_status}`}>
              <Text size="sm">{data.parse_error ?? 'No further detail recorded.'}</Text>
              <Text size="xs" c="dimmed" mt={4}>
                The file is still catalogued. TrackLedger records what it could not read rather
                than omitting the file.
              </Text>
            </Alert>
          )}

          {data.artwork.length > 0 && (
            <Group gap="sm">
              {data.artwork.map((art) => (
                <Stack key={art.sha256} gap={4} align="center">
                  {art.has_thumbnail ? (
                    <Image
                      src={api.artworkUrl(art.sha256)}
                      w={120}
                      h={120}
                      radius="sm"
                      alt={art.description ?? 'Embedded artwork'}
                    />
                  ) : (
                    <Alert color="yellow" variant="light" p="xs">
                      <Text size="xs">{art.thumbnail_error ?? 'No thumbnail'}</Text>
                    </Alert>
                  )}
                  <Text size="xs" c="dimmed">
                    {art.width ?? '?'}×{art.height ?? '?'} · {art.mime_type ?? 'unknown'}
                  </Text>
                </Stack>
              ))}
            </Group>
          )}

          <Section title="Metadata">
            <Rows
              rows={[
                ['Artist', data.artist],
                ['Title', data.title],
                ['Album', data.album],
                ['Genre', data.genre],
                ['Year', data.year],
                ['Track', data.track_number],
                ['BPM (from tag)', data.bpm],
                ['Key (from tag)', data.musical_key],
              ]}
            />
          </Section>

          <Section title="Audio, measured from the file">
            <Rows
              rows={[
                ['Duration', data.duration_seconds ? `${data.duration_seconds.toFixed(2)} s` : null],
                ['Bitrate', data.bitrate_bps ? `${String(Math.round(data.bitrate_bps / 1000))} kbps` : null],
                ['Bitrate mode', data.bitrate_mode],
                ['Sample rate', data.sample_rate_hz ? `${String(data.sample_rate_hz)} Hz` : null],
                ['Channels', data.channels ? String(data.channels) : null],
                ['Size', data.size_bytes ? `${(data.size_bytes / 1024 / 1024).toFixed(2)} MB` : null],
              ]}
            />
          </Section>

          <Section title={`Raw frames (${String(data.raw_frames.length)})`}>
            <Text size="xs" c="dimmed" mb="xs">
              Captured exactly as read, including unknown and duplicated frames. These are kept so
              nothing in your tags is silently lost.
            </Text>
            <Table fz="xs" verticalSpacing={2}>
              <Table.Tbody>
                {data.raw_frames.map((frame, index) => (
                  <Table.Tr key={`${frame.key}-${String(index)}`}>
                    <Table.Td w={90}>
                      <Code>{frame.id}</Code>
                    </Table.Td>
                    <Table.Td>
                      <Text size="xs" lineClamp={2}>
                        {frame.value ?? (frame.kind === 'picture' ? '(embedded image)' : '—')}
                      </Text>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Section>

          <Section title="Identity">
            <Rows
              rows={[
                ['SHA-256', data.sha256],
                ['Tag versions', data.tag_versions.join(', ') || null],
                ['First seen', new Date(data.first_seen_at).toLocaleString()],
                ['Revisions', String(data.revisions.length)],
              ]}
            />
          </Section>
        </Stack>
      )}
    </Drawer>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Stack gap="xs">
      <Group gap="xs">
        <Text size="sm" fw={600} tt="uppercase" c="dimmed">
          {title}
        </Text>
      </Group>
      {children}
    </Stack>
  );
}

function Rows({ rows }: { rows: [string, string | null | undefined][] }) {
  return (
    <Table fz="sm" verticalSpacing={4}>
      <Table.Tbody>
        {rows.map(([label, value]) => (
          <Table.Tr key={label}>
            <Table.Td w={150} c="dimmed">
              {label}
            </Table.Td>
            <Table.Td>
              {value ? (
                <Text size="sm" ff={label === 'SHA-256' ? 'monospace' : undefined} fz={label === 'SHA-256' ? 'xs' : 'sm'}>
                  {value}
                </Text>
              ) : (
                <Badge variant="light" color="gray" size="xs">
                  not set
                </Badge>
              )}
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}
