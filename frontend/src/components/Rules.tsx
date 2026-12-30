import { useState } from 'react';
import { Alert, Anchor, Button, Card, Group, Loader, Modal, Stack, Text, Title } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, ApiError, type Rule, type RuleVersion } from '../api';
import { REVIEW_KEYS } from './metadataText';
import { RuleForm, type RuleStart } from './RuleForm';

/** The owner's saved rules: what each covers, changing it and stopping it. */

const NEW: RuleStart = { name: '', kind: 'accept_match', folder: null, settings: {} };

export function Rules({
  onShowTracks,
  onOpenArtists,
  onOpenTidying,
  onOpenNaming,
}: {
  onShowTracks: (rule: Rule) => void;
  onOpenArtists: () => void;
  onOpenTidying?: () => void;
  onOpenNaming?: () => void;
}) {
  const [editing, setEditing] = useState<RuleStart | null>(null);
  const { data, error } = useQuery({ queryKey: ['metadata-rules'], queryFn: api.rules });
  const elsewhere = [
    { label: 'Artist names', open: onOpenArtists },
    ...(onOpenTidying ? [{ label: 'Credit tidying on Settings', open: onOpenTidying }] : []),
    ...(onOpenNaming ? [{ label: 'Naming', open: onOpenNaming }] : []),
  ];

  return (
    <Stack gap="md" style={{ overflowWrap: 'anywhere' }}>
      {error && (
        <Alert color="red" title="Could not load the rules">
          {error.message}
        </Alert>
      )}
      {!data && !error && <Loader />}
      {data && data.rules.length === 0 && (
        <Text size="sm">
          No rules. A rule accepts matches for tracks you add later, so you do not have to.
        </Text>
      )}
      <Group>
        <Button onClick={() => setEditing(NEW)}>New rule</Button>
      </Group>
      {data?.rules.map((rule) => (
        <RuleCard
          key={rule.rule_key}
          rule={rule}
          onEdit={() => setEditing(rule)}
          onShowTracks={() => onShowTracks(rule)}
        />
      ))}
      {data && data.revoked.length > 0 && (
        <Stack gap={4}>
          <Title order={5}>Revoked</Title>
          {data.revoked.map((old) => (
            <Past key={old.rule_key + old.decided_at} version={old} />
          ))}
        </Stack>
      )}
      <Group gap="sm">
        <Text size="sm" c="dimmed">
          Set elsewhere:
        </Text>
        {elsewhere.map(({ label, open }) => (
          <Anchor key={label} component="button" type="button" size="sm" onClick={open}>
            {label}
          </Anchor>
        ))}
      </Group>
      <Modal
        opened={editing !== null}
        onClose={() => setEditing(null)}
        title={editing?.rule_key ? 'Edit rule' : 'New rule'}
        size="lg"
      >
        {editing && <RuleForm initial={editing} onClose={() => setEditing(null)} />}
      </Modal>
    </Stack>
  );
}

function Past({ version }: { version: RuleVersion }) {
  const ended = version.revoked_at && new Date(version.revoked_at).toLocaleDateString();
  return (
    <Text size="xs" c="dimmed">
      {version.name}: {version.sentence}{' '}
      {version.revoke_reason === 'replaced' ? 'Changed' : 'Revoked'} {ended}.
    </Text>
  );
}

function RuleCard({
  rule,
  onEdit,
  onShowTracks,
}: {
  rule: Rule;
  onEdit: () => void;
  onShowTracks: () => void;
}) {
  const [revoking, setRevoking] = useState(false);
  const [history, setHistory] = useState(false);

  return (
    <Card withBorder radius="md" padding="sm" role="group" aria-label={rule.name}>
      <Stack gap="xs" align="flex-start">
        <Title order={4}>{rule.name}</Title>
        <Text size="sm">{rule.sentence}</Text>
        <Text size="xs" c="dimmed">
          Covers {rule.covers.toLocaleString()} {rule.covers === 1 ? 'track' : 'tracks'} now.
        </Text>
        {!revoking && (
          <Group gap="xs">
            <Button size="xs" variant="light" onClick={onEdit}>
              Edit
            </Button>
            <Button size="xs" variant="default" onClick={() => setRevoking(true)}>
              Revoke
            </Button>
            {rule.history.length > 0 && (
              <Button size="xs" variant="subtle" onClick={() => setHistory(!history)}>
                History
              </Button>
            )}
          </Group>
        )}
        {revoking && (
          <Revoke
            ruleKey={rule.rule_key}
            // A kept value has nothing to accept in its place.
            keepable={rule.kind !== 'keep_value'}
            onShowTracks={onShowTracks}
            onClose={() => setRevoking(false)}
          />
        )}
        {history && rule.history.map((old) => <Past key={old.decided_at} version={old} />)}
      </Stack>
    </Card>
  );
}

function Revoke({
  ruleKey,
  keepable,
  onShowTracks,
  onClose,
}: {
  ruleKey: string;
  keepable: boolean;
  onShowTracks: () => void;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const preview = useQuery({
    queryKey: ['metadata-revoke-preview', ruleKey],
    queryFn: () => api.previewRevoke(ruleKey),
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const revoke = useMutation({
    mutationFn: (digest: string) => api.revokeRule(ruleKey, digest),
    onSuccess: () =>
      Promise.all(
        [...REVIEW_KEYS, 'metadata-file'].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      ),
    onError: (error) => {
      if (error instanceof ApiError && error.batch?.code === 'tracks_changed') void preview.refetch();
    },
  });
  const data = preview.data;
  const failure = preview.error ?? revoke.error;

  return (
    <Alert color="yellow" w="100%">
      <Stack gap="xs" align="flex-start">
        {!data && !preview.error && <Loader size="sm" />}
        {!!data?.tracks && (
          <Text size="sm">
            {data.tracks.toLocaleString()}{' '}
            {data.tracks === 1 ? 'match goes' : 'matches go'} back to waiting.
          </Text>
        )}
        {!!data?.albums && (
          <Text size="sm">
            {data.albums.toLocaleString()} {data.albums === 1 ? 'album goes' : 'albums go'} back to
            waiting.
          </Text>
        )}
        {!!data?.approvals_ending && (
          <Text size="sm">
            {data.approvals_ending.toLocaleString()}{' '}
            {data.approvals_ending === 1 ? 'approval stops' : 'approvals stop'} counting.
          </Text>
        )}
        {keepable && !!data && data.tracks + data.albums > 0 && (
          <Text size="sm">
            To keep them,{' '}
            <Anchor component="button" type="button" size="sm" onClick={onShowTracks}>
              accept these
            </Anchor>{' '}
            first.
          </Text>
        )}
        {failure && <Text size="sm">{failure.message}</Text>}
        <Group gap="xs">
          <Button
            size="compact-sm"
            disabled={!data || preview.isFetching}
            loading={revoke.isPending}
            onClick={() => data && revoke.mutate(data.digest)}
          >
            Revoke rule
          </Button>
          <Button size="compact-sm" variant="default" onClick={onClose}>
            Cancel
          </Button>
        </Group>
      </Stack>
    </Alert>
  );
}
