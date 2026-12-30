import { QualityWords } from './Quality';
import { FileControls } from '../components/FileControls';
import { Alert, Badge, Code, Drawer, Group, Image, Loader, Stack, Table, Text, Title } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, type FileProjection } from '../api';
import { MatchSummary } from './MatchSummary';
import { stateWords, VIEW_LABEL } from './projection';
import { ChangeSummary, fieldLabel, TYPE_LABEL } from './proposalText';

/**
 * Everything observed about one file.
 *
 * Shows the native metadata as well as the typed fields, because CAT-03 keeps
 * both and the native capture is the authoritative one. A custom frame a DJ
 * added twenty years ago should be visible here, not quietly absent — and from
 * 0.2.5 that includes a repeated Vorbis comment and a freeform MP4 atom.
 *
 * Native values are rendered as text by Mantine, never as HTML. They come from
 * the owner's own files, but a tag is still untrusted input.
 */
export function FileDetailDrawer({
  fileId,
  onClose,
  onOpenMetadata,
}: {
  fileId: string | null;
  onClose: () => void;
  onOpenMetadata?: (fileId: string) => void;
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
            <Group gap="xs" wrap="nowrap" align="center" justify="space-between">
              <Title order={4} style={{ flex: 1, minWidth: 0, wordBreak: 'break-word' }}>
                {data.title ?? data.path.split('/').pop()}
              </Title>
              <FileControls file={data} />
            </Group>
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

          <PlannedChanges fileId={data.id} />

          {data.kind === 'audio_supported' && (
            <Section title="MusicBrainz match">
              <MatchSummary fileId={data.id} onOpen={onOpenMetadata} />
            </Section>
          )}

          <Text size="sm" fw={600}>
            Everything below is the file as it is now.
          </Text>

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
                  <Text size="xs" c="dimmed">
                    {art.source ?? 'unknown source'}
                    {/* MP4 cover atoms carry no picture type, so an absent one
                        there is the format's limit rather than a gap in the
                        file. Saying which structure it came from is what makes
                        the difference readable. */}
                    {art.picture_type !== null && ` · type ${String(art.picture_type)}`}
                    {art.picture_type === null && art.source === 'mp4-covr' && ' · no type (MP4)'}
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

          <Section title="Format">
            <Rows
              rows={[
                ['Container', data.container ? data.container.toUpperCase() : null],
                ['Codec', data.audio_codec ? data.audio_codec.toUpperCase() : null],
                ['Codec detail', data.codec],
                [
                  'Compression',
                  data.lossless === null
                    ? null
                    : data.lossless
                      ? 'Lossless'
                      : 'Lossy',
                ],
                // Recorded for lossless codecs only. AAC reports 16 through
                // Mutagen and it means nothing, so it is deliberately absent
                // rather than stored as a number that looks like evidence.
                ['Bit depth', data.bit_depth ? `${String(data.bit_depth)}-bit` : null],
              ]}
            />
            {data.lossless === true && (
              <Text size="xs" c="dimmed">
                Lossless describes the codec, not where the audio came from. An MP3 decoded and
                re-encoded to a lossless format is lossless from that point and no better than
                the MP3 it came from.
              </Text>
            )}
          </Section>

          <Section title="Audio, measured from the file">
            <Rows
              rows={[
                ['Duration', data.duration_seconds ? `${data.duration_seconds.toFixed(2)} s` : null],
                ['Bitrate', data.bitrate_bps ? `${String(Math.round(data.bitrate_bps / 1000))} kbps` : null],
                ['Bitrate measured from', bitrateSourceLabel(data.bitrate_source)],
                ['Bitrate mode', data.bitrate_mode],
                ['Sample rate', data.sample_rate_hz ? `${String(data.sample_rate_hz)} Hz` : null],
                ['Channels', data.channels ? String(data.channels) : null],
                ['Size', data.size_bytes ? `${(data.size_bytes / 1024 / 1024).toFixed(2)} MB` : null],
              ]}
            />
            {data.bitrate_source === 'container_header' && data.lossless === true && (
              <Alert color="yellow" variant="light" p="xs">
                <Text size="xs">
                  This bitrate is declared by the container. For ALAC it is the decoded PCM rate,
                  which is far higher than what the file actually stores — so it is not a measure
                  of size or quality, and it does not compare with an MP3&apos;s.
                </Text>
              </Alert>
            )}
          </Section>

          {data.quality && (
            <Section title="Signs to check">
              <QualityWords quality={data.quality} />
            </Section>
          )}

          <Section title={`Native metadata (${String(data.raw_frames.length)})`}>
            <Text size="xs" c="dimmed" mb="xs">
              Captured exactly as read — ID3 frames, Vorbis comments or MP4 atoms, including
              unknown and repeated entries in their original order and case. These are kept so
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
                        {frame.value ?? nativeEntryFallback(frame.kind)}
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
                ['Metadata format', data.tag_versions.join(', ') || null],
                ['First seen', new Date(data.first_seen_at).toLocaleString()],
                ['Revisions', String(data.revisions.length)],
                [
                  'Read by',
                  data.revisions.find((revision) => revision.is_current)?.reader_version ?? null,
                ],
              ]}
            />
          </Section>
        </Stack>
      )}
    </Drawer>
  );
}

/** What approved and proposed changes would do to this file, beside what it is now. */
function PlannedChanges({ fileId }: { fileId: string }) {
  const { data, error } = useQuery({
    queryKey: ['file-projection', fileId],
    queryFn: () => api.fileProjection(fileId),
  });
  return (
    <Section title="Planned changes">
      {error && <Alert color="red">Could not load planned changes. {error.message}</Alert>}
      {data && <Planned data={data} />}
    </Section>
  );
}

function Planned({ data }: { data: FileProjection }) {
  const fieldValue = (field: string, value: string | null, observed: string | null) => {
    // Other pictures may stay when the front cover goes, so it is not called empty.
    if (field === 'artwork' && observed !== null && value !== observed)
      return value === null ? 'front cover removed' : 'another front cover';
    if (value === null) return 'empty';
    return field === 'artwork' ? 'has artwork' : value;
  };
  const rows = [
    {
      field: 'state',
      label: 'File',
      values: [data.state.observed, data.state.approved, data.state.all_proposed].map(stateWords),
      changed: !!(data.state.approved_action_id ?? data.state.proposed_action_id),
    },
    ...data.fields.map((row) => ({
      field: row.field,
      label: fieldLabel(row.field),
      values: [row.observed, row.approved, row.all_proposed].map((v) =>
        fieldValue(row.field, v, row.observed),
      ),
      changed: !!(row.approved_action_id ?? row.proposed_action_id),
    })),
  ].filter((row) => row.changed);
  const waiting = data.waiting.reduce((most, row) => Math.max(most, row.count), 0);
  return (
    <Stack gap="xs">
      {rows.length === 0 ? (
        <Text size="sm">No proposal would change this file in either projected view.</Text>
      ) : (
        <>
          <Text size="sm">The last two columns are projected. Your files have not changed.</Text>
          <Table fz="xs" verticalSpacing={4} horizontalSpacing={6}>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>What</Table.Th>
                <Table.Th>{VIEW_LABEL.observed}</Table.Th>
                <Table.Th>{VIEW_LABEL.approved}</Table.Th>
                <Table.Th>{VIEW_LABEL.all_proposed}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {rows.map((row) => (
                <Table.Tr key={row.field}>
                  <Table.Td>{row.label}</Table.Td>
                  {row.values.map((value, index) => (
                    <Table.Td key={index} style={{ overflowWrap: 'anywhere' }}>
                      {value}
                    </Table.Td>
                  ))}
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
        </>
      )}
      {waiting > 0 && (
        <Text size="sm">
          An approved change here is waiting on {waiting} other{' '}
          {waiting === 1 ? 'decision' : 'decisions'}.
        </Text>
      )}
      {data.not_applied.length > 0 && (
        <Alert color="yellow" title="Not included in the projected values">
          <Stack gap="xs">
            {data.not_applied.map((row) => (
              <Stack key={row.action_id} gap={0}>
                <Text size="xs" fw={600}>
                  {TYPE_LABEL[row.type]} ({row.decision === 'approved' ? 'approved' : 'not decided'})
                </Text>
                <ChangeSummary type={row.type} changes={row.changes} />
                <Text size="xs">{row.message}</Text>
              </Stack>
            ))}
          </Stack>
        </Alert>
      )}
    </Stack>
  );
}

/** Where a bitrate came from, which decides what it can be compared with. */
function bitrateSourceLabel(source: string | null): string | null {
  switch (source) {
    case 'frame_header':
      return 'The audio frame headers';
    case 'frame_sizes':
      return 'Actual compressed frame sizes';
    case 'container_header':
      return 'Declared by the container';
    default:
      return null;
  }
}

/** What a native entry with no text value is. Stated rather than shown as a
 * dash, because "present and not text" is different from "absent". */
function nativeEntryFallback(kind: string | undefined): string {
  switch (kind) {
    case 'picture':
      return '(embedded image)';
    case 'block':
      return '(present; contents not captured by this release)';
    case 'binary':
    case 'freeform':
      return '(binary value)';
    case 'stream':
      return '(stream information)';
    default:
      return '—';
  }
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
                <Text
                  size="sm"
                  ff={label === 'SHA-256' ? 'monospace' : undefined}
                  fz={label === 'SHA-256' ? 'xs' : 'sm'}
                  style={{ overflowWrap: 'anywhere' }}
                >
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
