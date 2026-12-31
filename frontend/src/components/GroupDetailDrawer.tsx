import { FileControls } from '../components/FileControls';
import { useState } from 'react';
import {
  Alert, Badge, Button, Card, Code, Drawer, Group, Loader, Radio, ScrollArea, Stack,
  Table, Text, Title, Tooltip,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, api, type DeclinedValue, type Disposition, type GroupMember } from '../api';
import { QualityShort } from './Quality';
import { SIGNS_DO_NOT_CHOOSE } from './qualityText';

/**
 * One review group, with its members compared side by side.
 *
 * This is where the release is used, and four things it does are deliberate.
 *
 * **The claim is shown before the members.** "Identical files" and "probably
 * the same recording" lead to different decisions, and the caution that comes
 * with each is served by the API rather than written here, so there is one copy
 * of the semantics.
 *
 * **A bitrate is never shown without where it came from.** An ALAC file's
 * declared rate is the decoded PCM rate — about ten times what it stores — so
 * the number alone invites exactly the wrong conclusion.
 *
 * **Every row an owner might act on is reachable**: choose a keeper, retain
 * everything, mark a copy unwanted, revisit a decision. Retaining all is a
 * first-class button rather than something to assemble from three clicks,
 * because "they are both wanted" is a common and correct answer.
 *
 * **A refusal is shown with the groups it names.** Marking every copy unwanted
 * is refused, and the refusal says which group would be left with nothing — so
 * the owner can go and look at it rather than guess.
 */
export function GroupDetailDrawer({
  groupKey,
  onClose,
}: {
  groupKey: string | null;
  onClose: () => void;
}) {
  // A group reached from inside the drawer, shown until the drawer closes.
  const [followed, setFollowed] = useState<string | null>(null);
  const shown = followed ?? groupKey;
  const close = () => {
    setFollowed(null);
    onClose();
  };
  return (
    <Drawer
      opened={groupKey !== null}
      onClose={close}
      position="right"
      size="80rem"
      title={<Text fw={600}>Review group</Text>}
    >
      {/* Keyed on the group, so the in-progress choices reset when a different
          group is opened. Remounting is the whole mechanism: synchronising
          form state to fetched data in an effect is the version of this that
          cascades renders and drops edits. */}
      {groupKey !== null && shown !== null && (
        <GroupBody key={shown} groupKey={shown} onOpenGroup={setFollowed} />
      )}
    </Drawer>
  );
}

function GroupBody({
  groupKey,
  onOpenGroup,
}: {
  groupKey: string;
  onOpenGroup: (key: string) => void;
}) {
  const client = useQueryClient();
  /**
   * Only what the owner has changed in this sitting.
   *
   * The effective disposition is this overlaid on what is recorded, rather
   * than a copy of it — so opening a reviewed group shows its decisions
   * without this component having to keep them in step.
   */
  const [choice, setChoice] = useState<Record<string, Disposition>>({});
  const [refusal, setRefusal] = useState<ApiError | null>(null);

  const { data, isPending, error } = useQuery({
    queryKey: ['duplicate-group', groupKey],
    queryFn: () => api.duplicateGroup(groupKey),
  });

  const recorded: Record<string, Disposition> = {};
  for (const member of data?.members ?? []) {
    // A decision made against bytes that have since changed is not applied,
    // so it must not appear pre-selected either.
    if (member.disposition && !member.decision_is_stale) {
      recorded[member.file_id] = member.disposition;
    }
  }
  const effective = { ...recorded, ...choice };

  const refresh = () => {
    void client.invalidateQueries({ queryKey: ['duplicate-group', groupKey] });
    void client.invalidateQueries({ queryKey: ['duplicate-groups'] });
    void client.invalidateQueries({ queryKey: ['duplicate-summary'] });
    void client.invalidateQueries({ queryKey: ['overview'] });
  };

  const record = useMutation({
    mutationFn: (decisions: { file_id: string; disposition: Disposition }[]) =>
      api.recordGroupDecisions(groupKey, decisions),
    onSuccess: () => {
      setRefusal(null);
      refresh();
    },
    onError: (err) => setRefusal(err instanceof ApiError ? err : null),
  });

  const revoke = useMutation({
    mutationFn: (id: string) => api.revokeDecision(id),
    onSuccess: refresh,
    onError: (err) => setRefusal(err instanceof ApiError ? err : null),
  });

  const inherit = useMutation({
    mutationFn: ({ id, intent }: { id: string; intent: 'accepted' | 'declined' }) =>
      api.decideInheritance(id, intent),
    onSuccess: () => {
      setRefusal(null);
      refresh();
    },
    onError: (err) => setRefusal(err instanceof ApiError ? err : null),
  });

  const takeBack = useMutation({
    mutationFn: (ids: string[]) => api.takeBackDeclined(ids),
    onSuccess: () => {
      setRefusal(null);
      refresh();
    },
    onError: (err) => setRefusal(err instanceof ApiError ? err : null),
  });

  const recommended = data?.recommendation?.recommended_file_id ?? null;

  const chooseKeeper = (fileId: string) => {
    const next: Record<string, Disposition> = {};
    for (const member of data?.members ?? []) {
      next[member.file_id] = member.file_id === fileId ? 'keeper' : 'unwanted';
    }
    setChoice(next);
  };

  const retainEverything = () => {
    const next: Record<string, Disposition> = {};
    for (const member of data?.members ?? []) next[member.file_id] = 'retain';
    setChoice(next);
  };

  const keepCopy = (fileId: string) =>
    setChoice((current) => {
      const chosen = { ...recorded, ...current };
      const hasKeeper = Object.entries(chosen).some(
        ([id, disposition]) => id !== fileId && disposition === 'keeper',
      );
      return { ...current, [fileId]: hasKeeper ? 'retain' : 'keeper' };
    });

  const submit = () => {
    const decisions = Object.entries(effective).map(([file_id, disposition]) => ({
      file_id,
      disposition,
    }));
    if (decisions.length > 0) record.mutate(decisions);
  };

  return (
    <>
      {isPending && <Loader size="sm" />}
      {error && <Alert color="red">{error.message}</Alert>}

      {data && (
        <Stack gap="lg">
          <Card withBorder radius="md" padding="md">
            <Stack gap={6}>
              <Group gap="xs">
                <Badge variant="light">{data.meaning.label ?? data.relation}</Badge>
                <Text size="sm">{data.member_count} copies</Text>
              </Group>
              {data.meaning.claim && <Text size="sm">{data.meaning.claim}</Text>}
              {/* The caution matters more than the claim. Identical bytes are
                  not permission to remove a file. */}
              {data.meaning.caution && (
                <Text size="sm" c="yellow.4">
                  {data.meaning.caution}
                </Text>
              )}
              <Code block fz="xs">
                {data.group_key}
              </Code>
            </Stack>
          </Card>

          {data.stale_decisions.length > 0 && (
            <Alert color="yellow" title="Some decisions need looking at again">
              {data.stale_decisions.length} of these files changed since they were reviewed, so
              those decisions are no longer applied. They have not been discarded — decide again
              below.
            </Alert>
          )}

          {data.settled_by && (
            <Alert color="teal" title="Settled by a wider group">
              <Stack gap="xs" align="flex-start">
                <Text size="sm">
                  A wider group holds the same audio, and what you kept there covers these copies.
                  Nothing more is needed here.
                </Text>
                <Button
                  size="compact-sm"
                  variant="light"
                  onClick={() => data.settled_by && onOpenGroup(data.settled_by)}
                >
                  Open the wider group
                </Button>
              </Stack>
            </Alert>
          )}

          <Recommendation data={data} />

          <Stack gap="xs">
            <Title order={5}>Compare the copies</Title>
            {data.members.some((member) => member.quality) && (
              <Text size="xs" c="dimmed">
                {SIGNS_DO_NOT_CHOOSE}
              </Text>
            )}
            <ScrollArea>
              <MemberTable
                members={data.members}
                recommended={recommended}
                choice={effective}
                onChoose={(fileId, disposition) =>
                  setChoice((current) => ({ ...current, [fileId]: disposition }))
                }
              />
            </ScrollArea>
          </Stack>

          {refusal && (
            <Refusal
              refusal={refusal}
              groupKey={groupKey}
              members={data.members}
              choice={effective}
              onKeep={keepCopy}
              onOpenGroup={onOpenGroup}
            />
          )}

          <Group gap="sm">
            {recommended && (
              <Button size="sm" onClick={() => chooseKeeper(recommended)}>
                Accept the suggested keeper
              </Button>
            )}
            {/* First class, because "both are wanted" is a correct answer and
                should not need three clicks to express. */}
            <Button size="sm" variant="default" onClick={retainEverything}>
              Keep all {data.member_count}
            </Button>
            <Button
              size="sm"
              variant="filled"
              color="indigo"
              loading={record.isPending}
              disabled={Object.keys(effective).length === 0}
              onClick={submit}
            >
              Save decisions
            </Button>
            <Text size="xs" c="dimmed">
              Saving records what you want. Nothing is moved, changed or deleted.
            </Text>
          </Group>

          {data.inheritance.length > 0 && (
            <Inheritance
              rows={data.inheritance}
              members={data.members}
              onDecide={(id, intent) => inherit.mutate({ id, intent })}
              pending={inherit.isPending}
            />
          )}

          {data.declined.length > 0 && (
            <Declined
              rows={data.declined}
              onTakeBack={(ids) => takeBack.mutate(ids)}
              pending={takeBack.isPending}
            />
          )}

          <Evidence members={data.members} />

          {data.decision_history.length > 0 && (
            <History
              history={data.decision_history}
              members={data.members}
              onRevoke={(id) => revoke.mutate(id)}
              pending={revoke.isPending}
            />
          )}
        </Stack>
      )}
    </>
  );
}

/** Why nothing was saved, naming the files and which one to keep. */
function Refusal({
  refusal,
  groupKey,
  members,
  choice,
  onKeep,
  onOpenGroup,
}: {
  refusal: ApiError;
  groupKey: string;
  members: GroupMember[];
  choice: Record<string, Disposition>;
  onKeep: (fileId: string) => void;
  onOpenGroup: (key: string) => void;
}) {
  return (
    <Alert color="red" title="Nothing was changed" style={{ overflowWrap: 'anywhere' }}>
      <Stack gap="sm">
        <Text size="sm">{refusal.message}</Text>
        {refusal.conflicts?.map((conflict) => {
          const { keep } = conflict;
          const here = keep && members.some((member) => member.file_id === keep.file_id);
          const kept = keep && ['keeper', 'retain'].includes(choice[keep.file_id] ?? '');
          return (
            <Stack key={conflict.group_key} gap={4} align="flex-start">
              <Text size="xs" c="dimmed">
                <Code fz="xs">{conflict.group_key}</Code> — {conflict.reason}
              </Text>
              {conflict.files?.map((file) => (
                <Text key={file.file_id} size="sm">
                  {file.path}
                </Text>
              ))}
              {keep && (
                <Text size="sm" fw={600}>
                  Keep this one: {keep.path}
                </Text>
              )}
              {keep === null && <Text size="sm">None of these copies can be played.</Text>}
              {here && !kept && (
                <Button size="compact-sm" variant="light" onClick={() => onKeep(keep.file_id)}>
                  Keep that copy
                </Button>
              )}
              {here && kept && <Text size="sm">Now marked to keep. Press Save decisions.</Text>}
              {conflict.group_key !== groupKey && !here && (
                <Button
                  size="compact-sm"
                  variant="light"
                  aria-label={`Open group ${conflict.group_key}`}
                  onClick={() => onOpenGroup(conflict.group_key)}
                >
                  Open that group
                </Button>
              )}
            </Stack>
          );
        })}
      </Stack>
    </Alert>
  );
}

function Recommendation({ data }: { data: NonNullable<Awaited<ReturnType<typeof api.duplicateGroup>>> }) {
  const recommendation = data.recommendation;
  if (!recommendation) {
    return (
      <Alert color="gray" title="No keeper suggested yet">
        Check for duplicates to get a suggestion, or choose for yourself below.
      </Alert>
    );
  }

  const keeper = data.members.find((member) => member.file_id === recommendation.recommended_file_id);
  const colour =
    recommendation.outcome === 'recommended'
      ? 'indigo'
      : recommendation.outcome === 'unresolved'
        ? 'yellow'
        : 'red';
  const title =
    recommendation.outcome === 'recommended'
      ? `Suggested keeper: ${keeper?.path ?? '—'}`
      : recommendation.outcome === 'unresolved'
        ? 'Held for you to decide'
        : 'No valid copy in this group';

  const explanation = recommendation.explanation as {
    summary?: string;
    criterion?: string;
    comparisons?: { a: string; b: string; verdict: string; reason: string }[];
    unresolved_pairs?: { a: string; b: string; reason: string }[];
  };

  return (
    <Alert color={colour} title={title}>
      <Stack gap={6}>
        {/* DUP-05's "show why". A recommendation without its reasoning is an
            oracle, and an oracle is not something an owner can disagree with
            intelligently. */}
        <Text size="sm">{explanation.summary ?? recommendation.summary}</Text>
        {(explanation.unresolved_pairs ?? []).map((pair, index) => (
          <Text key={index} size="xs" c="dimmed">
            {pair.a} vs {pair.b} — {pair.reason}
          </Text>
        ))}
        {recommendation.outcome === 'recommended' && (explanation.comparisons ?? []).length > 0 && (
          <details>
            <summary style={{ cursor: 'pointer', fontSize: 12 }}>
              How the copies compared
            </summary>
            <Stack gap={2} mt={6}>
              {(explanation.comparisons ?? []).map((comparison, index) => (
                <Text key={index} size="xs" c="dimmed">
                  {comparison.a} vs {comparison.b}: <b>{comparison.verdict}</b> — {comparison.reason}
                </Text>
              ))}
            </Stack>
          </details>
        )}
      </Stack>
    </Alert>
  );
}

/** Bytes as a readable size. Informational only — no saving is projected. */
function size(bytes: number | null): string {
  if (bytes === null) return '—';
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? `${mb.toFixed(1)} MB` : `${(bytes / 1024).toFixed(0)} KB`;
}

function duration(seconds: number | null): string {
  if (seconds === null) return '—';
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

/**
 * How the bitrate was obtained, in words rather than as a column name.
 *
 * `container_header` is the one that matters: for ALAC it is the *decoded* PCM
 * rate, so the figure describes the stream's uncompressed form rather than
 * what the file stores. Showing the number without this is how somebody
 * concludes a 2-second ALAC file is 1,411 kbps and therefore the best copy.
 */
const BITRATE_SOURCE_LABEL: Record<string, string> = {
  frame_header: 'measured from the audio frames',
  frame_sizes: 'derived from the stored frame sizes',
  container_header: 'declared by the container — for ALAC this is the decoded rate, not what is stored',
};

function MemberTable({
  members,
  recommended,
  choice,
  onChoose,
}: {
  members: GroupMember[];
  recommended: string | null;
  choice: Record<string, Disposition>;
  onChoose: (fileId: string, disposition: Disposition) => void;
}) {
  const tagCount = (member: GroupMember) =>
    Object.values(member.tags).filter((value) => value && value.trim()).length;

  return (
    <Table striped withTableBorder fz="xs" verticalSpacing={6}>
      <Table.Thead>
        <Table.Tr>
          <Table.Th>Path</Table.Th>
          <Table.Th>Format</Table.Th>
          <Table.Th>Audio</Table.Th>
          <Table.Th>Length</Table.Th>
          <Table.Th>Size</Table.Th>
          <Table.Th>Tags</Table.Th>
          <Table.Th>Art</Table.Th>
          <Table.Th>Keep?</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {members.map((member) => (
          <Table.Tr key={member.file_id}>
            <Table.Td>
              <Stack gap={2}>
                <Group gap="xs" wrap="nowrap" align="flex-start" justify="space-between">
                  <Text fz="xs" style={{ wordBreak: 'break-all', flex: 1, minWidth: 0 }}>
                    {member.path}
                  </Text>
                  <FileControls file={member} />
                </Group>
                <Group gap={4}>
                  {member.file_id === recommended && (
                    <Badge size="xs" color="indigo">
                      suggested
                    </Badge>
                  )}
                  {!member.valid && (
                    <Badge size="xs" color="red">
                      {member.parse_status}
                    </Badge>
                  )}
                  {member.decision_is_stale && (
                    <Badge size="xs" color="yellow">
                      changed since reviewed
                    </Badge>
                  )}
                </Group>
                {member.quality && (
                  <Stack gap={0} miw={160} role="group" aria-label="Signs to check">
                    <Text fz="xs" fw={600}>
                      Signs to check
                    </Text>
                    <QualityShort quality={member.quality} />
                  </Stack>
                )}
              </Stack>
            </Table.Td>
            <Table.Td>
              <Stack gap={0}>
                <Text fz="xs">{member.container ?? '—'}</Text>
                <Text fz="xs" c="dimmed">
                  {member.audio_codec ?? '—'}
                  {member.lossless ? ' · lossless' : ''}
                </Text>
              </Stack>
            </Table.Td>
            <Table.Td>
              <Stack gap={0}>
                {member.bitrate_bps !== null ? (
                  <Tooltip
                    multiline
                    w={280}
                    withArrow
                    label={
                      BITRATE_SOURCE_LABEL[member.bitrate_source ?? ''] ??
                      'the way this was obtained was not recorded'
                    }
                  >
                    <Text fz="xs" style={{ cursor: 'help', textDecoration: 'underline dotted' }}>
                      {Math.round(member.bitrate_bps / 1000)} kbps
                    </Text>
                  </Tooltip>
                ) : (
                  <Text fz="xs" c="dimmed">
                    no bitrate
                  </Text>
                )}
                <Text fz="xs" c="dimmed">
                  {member.sample_rate_hz ? `${(member.sample_rate_hz / 1000).toFixed(1)} kHz` : '—'}
                  {member.bit_depth ? ` · ${member.bit_depth}-bit` : ''}
                  {member.channels ? ` · ${member.channels} ch` : ''}
                </Text>
              </Stack>
            </Table.Td>
            <Table.Td>{duration(member.duration_seconds)}</Table.Td>
            <Table.Td>{size(member.size_bytes)}</Table.Td>
            <Table.Td>
              <Tooltip
                multiline
                w={260}
                withArrow
                label={
                  Object.entries(member.tags)
                    .filter(([, value]) => value && value.trim())
                    .map(([field, value]) => `${field}: ${value}`)
                    .join('\n') || 'no tags at all'
                }
              >
                <Text fz="xs" style={{ cursor: 'help' }}>
                  {tagCount(member)} field{tagCount(member) === 1 ? '' : 's'}
                </Text>
              </Tooltip>
            </Table.Td>
            <Table.Td>
              <Artwork images={member.artwork} />
            </Table.Td>
            <Table.Td>
              <Radio.Group
                value={choice[member.file_id] ?? ''}
                onChange={(value) => onChoose(member.file_id, value as Disposition)}
              >
                <Stack gap={2}>
                  <Radio size="xs" value="keeper" label="Keeper" disabled={!member.valid} />
                  <Radio size="xs" value="retain" label="Also keep" />
                  <Radio size="xs" value="unwanted" label="Not wanted" />
                </Stack>
              </Radio.Group>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}

/** The first embedded image, with its declared dimensions where it has any. */
function Artwork({ images }: { images: GroupMember['artwork'] }) {
  const first = images[0];
  if (!first) {
    return (
      <Text fz="xs" c="dimmed">
        none
      </Text>
    );
  }
  return (
    <Group gap={4} wrap="nowrap">
      <img
        src={api.artworkUrl(first.sha256)}
        alt=""
        width={28}
        height={28}
        style={{ borderRadius: 3, objectFit: 'cover' }}
      />
      <Text fz="xs" c="dimmed">
        {/* FLAC records 0 for undeclared dimensions, so absent and zero are
            the same answer and neither is a size. */}
        {first.width && first.height ? `${first.width} x ${first.height}` : 'size undeclared'}
      </Text>
    </Group>
  );
}

/**
 * Evidence per copy, with its algorithm, version and limitations.
 *
 * Collapsed by default: it is the answer to "why do you think these are the
 * same?", which is a question asked occasionally and answered precisely rather
 * than one to put in front of every reader.
 */
function Evidence({ members }: { members: GroupMember[] }) {
  return (
    <Stack gap="xs">
      <Title order={5}>Evidence</Title>
      {members.map((member) => (
        <details key={member.file_id}>
          <summary style={{ cursor: 'pointer', fontSize: 12 }}>{member.path}</summary>
          <Stack gap={4} mt={6} ml="md">
            {member.evidence.length === 0 && (
              <Text fz="xs" c="dimmed">
                The check for duplicates has recorded nothing for this copy yet.
              </Text>
            )}
            {member.evidence.map((item) => (
              <Card key={item.mechanism} withBorder radius="sm" padding="xs">
                <Group gap="xs" wrap="nowrap">
                  <Badge
                    size="xs"
                    color={
                      item.status === 'ok'
                        ? 'green'
                        : item.status === 'failed'
                          ? 'red'
                          : 'gray'
                    }
                  >
                    {item.mechanism}
                  </Badge>
                  <Text fz="xs" c="dimmed">
                    {item.algorithm} {item.algorithm_version}
                  </Text>
                </Group>
                {item.status !== 'ok' && (
                  <Text fz="xs" c="dimmed" mt={4}>
                    {String((item.detail as { reason?: string }).reason ?? item.status)}
                  </Text>
                )}
                {item.status === 'ok' && item.value && (
                  <Code fz={10} block mt={4}>
                    {item.value.slice(0, 32)}…
                  </Code>
                )}
                {Array.isArray((item.detail as { limitations?: string[] }).limitations) && (
                  <Stack gap={2} mt={4}>
                    {((item.detail as { limitations?: string[] }).limitations ?? []).map(
                      (line, index) => (
                        <Text key={index} fz={10} c="yellow.5">
                          {line}
                        </Text>
                      ),
                    )}
                  </Stack>
                )}
              </Card>
            ))}
          </Stack>
        </details>
      ))}
    </Stack>
  );
}

function Inheritance({
  rows,
  members,
  onDecide,
  pending,
}: {
  rows: NonNullable<Awaited<ReturnType<typeof api.duplicateGroup>>>['inheritance'];
  members: GroupMember[];
  onDecide: (id: string, intent: 'accepted' | 'declined') => void;
  pending: boolean;
}) {
  const pathOf = (fileId: string) =>
    members.find((member) => member.file_id === fileId)?.path ?? fileId;

  return (
    <Stack gap="xs">
      <Title order={5}>Metadata the keeper is missing</Title>
      <Text size="xs" c="dimmed">
        Accepting records what you want. Nothing is written to any file: simulate on the
        Proposals page to see it as a proposed change. Declining covers the value from every copy
        of this track.
      </Text>
      {rows.map((row) => (
        <Card key={row.id} withBorder radius="sm" padding="xs">
          <Group justify="space-between" align="flex-start" wrap="nowrap">
            <Stack gap={2} style={{ flex: 1 }}>
              <Group gap="xs">
                <Badge size="xs" variant="light">
                  {row.field}
                </Badge>
                {row.conflict && (
                  <Badge size="xs" color="yellow">
                    competing values
                  </Badge>
                )}
                {row.intent === 'accepted' && (
                  <Badge size="xs" color="green">
                    {row.intent}
                  </Badge>
                )}
              </Group>
              <Text fz="xs">
                {row.proposed_value ? (
                  <>
                    <b>{row.proposed_value}</b> from {pathOf(row.source_file_id)}
                  </>
                ) : (
                  <>embedded artwork from {pathOf(row.source_file_id)}</>
                )}
              </Text>
              {row.rationale && (
                <Text fz="xs" c="dimmed">
                  {row.rationale}
                </Text>
              )}
              {/* Competing values are shown, never merged. A compilation copy's
                  album is correct for the compilation and wrong here. */}
              {row.conflicting_values.map((entry, index) => (
                <Text key={index} fz={10} c="dimmed">
                  “{entry.value}” — {entry.sources.join(', ')}
                </Text>
              ))}
            </Stack>
            {row.applies && (
              <Group gap={4} wrap="nowrap">
                <Button
                  size="compact-xs"
                  variant="light"
                  loading={pending}
                  onClick={() => onDecide(row.id, 'accepted')}
                >
                  Accept
                </Button>
                <Button
                  size="compact-xs"
                  variant="subtle"
                  loading={pending}
                  onClick={() => onDecide(row.id, 'declined')}
                >
                  Decline
                </Button>
              </Group>
            )}
          </Group>
        </Card>
      ))}
    </Stack>
  );
}

function Declined({
  rows,
  onTakeBack,
  pending,
}: {
  rows: DeclinedValue[];
  onTakeBack: (ids: string[]) => void;
  pending: boolean;
}) {
  return (
    <Stack gap="xs">
      <Title order={5}>What you declined</Title>
      <Text size="xs" c="dimmed">
        These are not suggested for this track again, whichever copy has them. A different value
        still is. If you take one back, it can be suggested again after the next check for duplicates.
      </Text>
      {rows.map((row) => (
        <Card key={row.ids.join()} withBorder radius="sm" padding="xs">
          <Group justify="space-between" align="flex-start" wrap="nowrap">
            <Group gap="xs" style={{ flex: 1, minWidth: 0 }}>
              <Badge size="xs" variant="light">
                {row.field}
              </Badge>
              {row.asset_sha256 ? (
                <Group gap={4} wrap="nowrap">
                  <img
                    src={api.artworkUrl(row.asset_sha256)}
                    alt=""
                    width={28}
                    height={28}
                    style={{ borderRadius: 3, objectFit: 'cover' }}
                  />
                  <Text fz="xs">embedded artwork</Text>
                </Group>
              ) : (
                <Text fz="xs" fw={700} style={{ overflowWrap: 'anywhere', minWidth: 0 }}>
                  {row.value}
                </Text>
              )}
            </Group>
            {/* Every row reads "Take back", so the accessible name carries the value. */}
            <Button
              size="compact-xs"
              variant="subtle"
              color="gray"
              loading={pending}
              style={{ flexShrink: 0 }}
              aria-label={`Take back ${row.field}: ${row.value ?? `image ${row.asset_sha256?.slice(0, 8) ?? ''}`}`}
              onClick={() => onTakeBack(row.ids)}
            >
              Take back
            </Button>
          </Group>
        </Card>
      ))}
    </Stack>
  );
}

function History({
  history,
  members,
  onRevoke,
  pending,
}: {
  history: NonNullable<Awaited<ReturnType<typeof api.duplicateGroup>>>['decision_history'];
  members: GroupMember[];
  onRevoke: (id: string) => void;
  pending: boolean;
}) {
  const pathOf = (fileId: string) =>
    members.find((member) => member.file_id === fileId)?.path ?? fileId;

  return (
    <Stack gap="xs">
      <Title order={5}>What you decided before</Title>
      <Text size="xs" c="dimmed">
        Withdrawn decisions are kept rather than erased, so the record of what you wanted survives.
      </Text>
      <Table fz="xs" verticalSpacing={4}>
        <Table.Tbody>
          {history.map((row) => (
            <Table.Tr key={row.id} opacity={row.revoked_at ? 0.5 : 1}>
              <Table.Td>{new Date(row.decided_at).toLocaleString()}</Table.Td>
              <Table.Td>{pathOf(row.file_id)}</Table.Td>
              <Table.Td>
                <Badge size="xs" variant="light">
                  {row.disposition}
                </Badge>
              </Table.Td>
              <Table.Td>{row.source === 'bulk_accept' ? 'bulk' : 'you'}</Table.Td>
              <Table.Td>
                {row.revoked_at ? (
                  <Text fz="xs" c="dimmed">
                    withdrawn ({row.revoke_reason})
                  </Text>
                ) : (
                  <Button
                    size="compact-xs"
                    variant="subtle"
                    color="gray"
                    loading={pending}
                    onClick={() => onRevoke(row.id)}
                  >
                    Withdraw
                  </Button>
                )}
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Stack>
  );
}
