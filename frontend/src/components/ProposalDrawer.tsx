import { useState, type ReactNode } from 'react';
import {
  Alert, Anchor, Badge, Button, Card, Drawer, Group, List, Loader, SimpleGrid, Stack, Text, Title,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, wasRefused, type CompetingProposal, type ProposalDetail, type ProposalFile, type Verdict } from '../api';
import { FileControls } from './FileControls';
import {
  ChangeSummary, CONFIDENCE_LABEL, DecisionBadge, describeDecision, EVIDENCE_LABEL, fieldLabel,
  TYPE_LABEL,
} from './proposalText';

type Act = 'revoke' | { verdict: Verdict; competing?: string[] };

/** Why a move cannot go ahead where planning it again, not simulating, is the way on. */
const MOVE_CODES = [
  'move_file_changed', 'template_changed', 'tags_changed', 'may_be_removed', 'places_changed',
  'destination_taken',
];

/** One proposal: why it was made, what it touches, what competes with it, and the decision. */
export function ProposalDrawer({
  id,
  onOpen,
  onClose,
  onChanged,
  onSimulate,
  onOpenNaming,
  onOpenMetadata,
}: {
  id: string | null;
  onOpen: (id: string) => void;
  onClose: () => void;
  onChanged: () => void;
  onSimulate: () => void;
  onOpenNaming?: () => void;
  onOpenMetadata?: (fileId: string) => void;
}) {
  return (
    <Drawer
      opened={id !== null}
      onClose={onClose}
      position="right"
      size="48rem"
      title={<Text fw={600}>Review proposal</Text>}
    >
      {id !== null && (
        <Body
          key={id}
          id={id}
          onOpen={onOpen}
          onChanged={onChanged}
          onSimulate={onSimulate}
          onOpenNaming={onOpenNaming}
          onOpenMetadata={onOpenMetadata}
        />
      )}
    </Drawer>
  );
}

function Body({
  id,
  onOpen,
  onChanged,
  onSimulate,
  onOpenNaming,
  onOpenMetadata,
}: {
  id: string;
  onOpen: (id: string) => void;
  onChanged: () => void;
  onSimulate: () => void;
  onOpenNaming?: () => void;
  onOpenMetadata?: (fileId: string) => void;
}) {
  const client = useQueryClient();
  const detail = useQuery({ queryKey: ['proposal', id], queryFn: () => api.proposal(id) });
  const [choosing, setChoosing] = useState(false);

  // A refusal usually means the proposal moved underneath the page, so both
  // outcomes reload it.
  const settled = () => {
    setChoosing(false);
    void client.invalidateQueries({ queryKey: ['proposal'] });
    onChanged();
  };
  // One mutation for all three, so only the latest refusal is ever on screen.
  const act = useMutation<
    { id: string; dependents_flagged?: { count: number; action_ids: string[] } },
    Error,
    Act
  >({
    mutationFn: (step) =>
      step === 'revoke'
        ? api.revokeProposalDecision(id)
        : api.decideProposal(id, step.verdict, step.competing),
    onSettled: settled,
  });

  if (detail.isPending) return <Loader size="sm" />;
  if (detail.error) return <Alert color="red">{detail.error.message}</Alert>;
  const data = detail.data;

  const competing = new Map<string, CompetingProposal>();
  for (const conflict of data.conflicts) {
    for (const other of conflict.competing) {
      if (!other.is_this && other.opposes) competing.set(other.id, other);
    }
  }
  const opposing = [...competing.values()];
  const approvedOpponent = opposing.find((other) => other.decision?.verdict === 'approved');
  const toReject = opposing.filter((other) => other.decision === null);
  const verdict = data.decision?.verdict;
  // A rejected proposal takes part in no conflict, so there is nothing to list
  // for "Choose this one" until the rejection is revoked.
  const conflicting = data.blocked === 'conflicting' && verdict === undefined;
  const busy = act.isPending;
  const failure = act.error;
  const flagged = act.variables === 'revoke' ? act.data?.dependents_flagged : undefined;
  const awaited = data.predecessors.filter(
    (row) =>
      row.status === 'proposed' &&
      row.decision !== 'rejected' &&
      !(row.decision === 'approved' && row.applies),
  );
  const waiting = verdict === 'approved' && data.waiting_count > 0;
  const move = data.type === 'move_file';
  // Planning again would end a move whose file may be removed, so that one is not sent there.
  const toNaming = move && data.blocked !== null && data.blocked !== 'may_be_removed' &&
    MOVE_CODES.includes(data.blocked) && (
    <Button size="compact-sm" onClick={onOpenNaming}>
      Go to Naming
    </Button>
  );

  // A typed value or an accepted match comes from no other file.
  const oneFile = data.counterpart.file_id === data.target.file_id;
  const source = data.evidence?.match?.url;
  const release = data.evidence?.match?.release;

  return (
    <Stack gap="lg">
      <Stack gap={6}>
        <Group gap="xs">
          <Title order={4}>{TYPE_LABEL[data.type]}</Title>
          <DecisionBadge decision={data.decision} stale={data.status === 'stale'} />
        </Group>
        <Text size="sm" style={{ overflowWrap: 'anywhere' }}>
          {data.target.path}
        </Text>
        <ChangeSummary
          type={data.type}
          changes={data.changes}
          keptPath={data.counterpart.path}
          writtenAs={data.written_as}
        />
      </Stack>

      {data.status === 'stale' && (
        <Alert color="yellow" title="Out of date">
          {move ? 'This move is no longer planned.' : 'A later simulation no longer proposes this.'}
        </Alert>
      )}
      {data.contested && (
        <Alert color="yellow" title="Approved, but now contradicted">
          Another proposal disagrees with this approval. Revoke it or reject the other one.
        </Alert>
      )}
      {data.needs_revalidation && (
        <Alert color="yellow" title="Needs revalidation">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{data.blocked_message}</Text>
            {move ? (
              <>
                <Text size="sm">
                  {data.blocked === 'may_be_removed'
                    ? 'Your approval is kept, and counts again once the removal is rejected.'
                    : 'Your approval is kept. Preview and plan again: it counts again if the move is the same.'}
                </Text>
                {toNaming}
              </>
            ) : (
              <>
                <Text size="sm">
                  Your approval is kept, but it is left out of the approved view. Simulate again: if
                  the same change is still proposed the approval counts again. If not, it ends and
                  you decide on the new proposal.
                </Text>
                <Button size="compact-sm" onClick={onSimulate}>
                  Simulate again
                </Button>
              </>
            )}
          </Stack>
        </Alert>
      )}
      {waiting && (
        <Alert color="blue" title="Waiting on another decision">
          <Stack gap="xs">
            <Text size="sm">
              This approval waits on {data.waiting_count} other{' '}
              {data.waiting_count === 1 ? 'decision' : 'decisions'}.
              {!move &&
                !data.needs_revalidation &&
                !data.contested &&
                ' It is still included in the approved view.'}
              {data.predecessors.some((row) => row.reason === 'same_folder_spelling') &&
                ' Only the spelling of the folder changes, so all its files have to move together.'}
            </Text>
            {awaited.map((row) => (
              <Group key={row.id} gap="xs" wrap="nowrap" align="flex-start">
                <Text size="xs" style={{ minWidth: 0, flex: 1, overflowWrap: 'anywhere' }}>
                  {TYPE_LABEL[row.type]}: {row.target_path}
                </Text>
                <Button size="compact-xs" variant="light" onClick={() => onOpen(row.id)}>
                  Open
                </Button>
              </Group>
            ))}
          </Stack>
        </Alert>
      )}
      {data.blocked && data.status === 'proposed' && !data.needs_revalidation && (
        <Alert color="yellow" title="Cannot be approved as it stands">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{data.blocked_message}</Text>
            {toNaming}
            {!move && ['rules_changed', 'source_changed', 'copies_changed', 'decision_changed'].includes(
              data.blocked,
            ) && (
              <Button size="compact-sm" onClick={onSimulate}>
                Simulate again
              </Button>
            )}
          </Stack>
        </Alert>
      )}
      {data.type === 'quarantine_file' && data.undecided_dependency_count > 0 && !waiting && (
        <Alert color="blue">
          Something is still to be copied from this file, and that proposal is undecided. See
          &ldquo;Waits for&rdquo; below.
        </Alert>
      )}

      {data.status === 'proposed' && (
        <Stack gap="xs">
          <Group gap="sm">
            {verdict !== 'approved' && data.blocked !== 'conflicting' && (
              <Button
                color="teal"
                disabled={busy || data.blocked !== null}
                onClick={() => act.mutate({ verdict: 'approved' })}
              >
                Approve
              </Button>
            )}
            {conflicting && (
              <Button
                disabled={busy || approvedOpponent !== undefined}
                onClick={() => setChoosing(true)}
              >
                Choose this one
              </Button>
            )}
            {verdict !== 'rejected' && (
              <Button
                color="red"
                variant="light"
                disabled={busy}
                onClick={() => act.mutate({ verdict: 'rejected' })}
              >
                Reject
              </Button>
            )}
            {data.decision && (
              <Button variant="default" disabled={busy} onClick={() => act.mutate('revoke')}>
                {verdict === 'approved' ? 'Revoke approval' : 'Revoke rejection'}
              </Button>
            )}
          </Group>
          {conflicting && approvedOpponent && (
            <Text size="sm">
              A competing proposal is already approved. Revoke that approval first.
            </Text>
          )}
          {data.blocked === 'conflicting' && verdict === 'rejected' && (
            <Text size="sm">To choose this one instead, revoke its rejection first.</Text>
          )}
          <Text size="xs" c="dimmed">
            Approving records your decision. It changes no files.
          </Text>
          {choosing && (
            <Alert color="blue" title="Choose this one?">
              <Stack gap="xs">
                <Text size="sm">
                  This approves the proposal above and rejects {toReject.length} competing{' '}
                  {toReject.length === 1 ? 'proposal' : 'proposals'}:
                </Text>
                <List size="sm" spacing={4}>
                  {toReject.map((other) => (
                    <List.Item key={other.id}>
                      <CompetingText other={other} />
                    </List.Item>
                  ))}
                </List>
                <Group gap="sm">
                  <Button
                    size="compact-sm"
                    loading={busy}
                    onClick={() =>
                      act.mutate({ verdict: 'approved', competing: toReject.map((o) => o.id) })
                    }
                  >
                    Approve this and reject {toReject.length}
                  </Button>
                  <Button size="compact-sm" variant="default" onClick={() => setChoosing(false)}>
                    Cancel
                  </Button>
                </Group>
              </Stack>
            </Alert>
          )}
        </Stack>
      )}

      {flagged && flagged.count > 0 && (
        <Alert color="yellow" title="Approval revoked. Other approvals depend on it">
          <Stack gap="xs">
            <Text size="sm">
              {flagged.count === 1
                ? '1 approved change now waits on a decision here.'
                : `${flagged.count.toLocaleString()} approved changes now wait on a decision here.`}{' '}
              Nothing was revoked for you.
              {flagged.count > flagged.action_ids.length &&
                ` The first ${flagged.action_ids.length} are listed.`}
            </Text>
            {flagged.action_ids.map((dependent, index) => (
              <Group key={dependent} gap="xs" wrap="nowrap" align="flex-start">
                <Text size="xs" style={{ minWidth: 0, flex: 1, overflowWrap: 'anywhere' }}>
                  {data.successors.find((row) => row.id === dependent)?.target_path ??
                    `Dependent proposal ${index + 1}`}
                </Text>
                <Button size="compact-xs" variant="light" onClick={() => onOpen(dependent)}>
                  Open
                </Button>
              </Group>
            ))}
          </Stack>
        </Alert>
      )}

      {/* Outside the block above: the reload may show a proposal that has no buttons. */}
      {failure && wasRefused(failure) && (
        <Alert color="red" title="Nothing was changed">
          {failure.message}
        </Alert>
      )}
      {failure && !wasRefused(failure) && (
        <Alert color="yellow" title="The outcome is unknown">
          No answer arrived, so your decision may or may not have been saved. The proposal is being
          reloaded: check the decision it shows. {failure.message}
        </Alert>
      )}

      <Section title="Why this is proposed">
        <List size="sm">
          {data.reasons.map((reason) => (
            <List.Item key={reason.code + reason.message}>{reason.message}</List.Item>
          ))}
        </List>
        <Text size="sm">
          Evidence: {EVIDENCE_LABEL[data.evidence_class]}.
          {!oneFile &&
            ` Confidence that both hold the same recording: ${CONFIDENCE_LABEL[data.confidence]}.`}
        </Text>
        {(data.evidence_class === 'measured' || data.evidence_class === 'measured_check') &&
          onOpenMetadata && (
            <Group>
              <Button
                size="compact-sm"
                variant="light"
                onClick={() => onOpenMetadata(data.target.file_id)}
              >
                {data.facet === 'musical_key'
                  ? 'Open the track to choose the related key'
                  : 'Open the track to choose half or double'}
              </Button>
            </Group>
          )}
        {source && (
          <Text size="sm">
            Source:{' '}
            <Anchor inherit href={source} target="_blank" rel="noreferrer noopener">
              MusicBrainz
            </Anchor>
          </Text>
        )}
        {((data.evidence_class === 'credit_format' && data.evidence?.match) ||
          (data.evidence_class === 'artist_mapping' &&
            data.reasons.some((reason) => reason.code === 'match_spelling'))) && (
          <Text size="sm">
            This also uses the MusicBrainz spelling you accepted. Rejecting it turns that down too.
          </Text>
        )}
        {release && (
          <Text size="sm">
            Release:{' '}
            <Anchor inherit href={release.url} target="_blank" rel="noreferrer noopener">
              {release.title}
            </Anchor>
          </Text>
        )}
      </Section>

      <Section title={oneFile ? 'The file' : 'The two files'}>
        <SimpleGrid cols={{ base: 1, sm: oneFile ? 1 : 2 }}>
          <FileCard
            label={data.type === 'quarantine_file' ? 'Would be set aside' : 'Would be changed'}
            file={data.target}
          />
          {!oneFile && (
            <FileCard
              label={data.type === 'quarantine_file' ? 'Would be kept' : 'Taken from'}
              file={data.counterpart}
            />
          )}
        </SimpleGrid>
      </Section>

      <Related title="Waits for" rows={data.predecessors} onOpen={onOpen} />
      <Related title="Waiting on this" rows={data.successors} onOpen={onOpen} />
      <Conflicts data={data} onOpen={onOpen} />
      <History data={data} />
    </Stack>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <Stack gap="xs">
      <Title order={5}>{title}</Title>
      {children}
    </Stack>
  );
}

function FileCard({ label, file }: { label: string; file: ProposalFile }) {
  const detail = useQuery({
    queryKey: ['file', file.file_id],
    queryFn: () => api.file(file.file_id),
  });
  const found = detail.data;
  return (
    <Card withBorder radius="md" padding="sm">
      <Stack gap={4}>
        <Group justify="space-between" wrap="nowrap">
          <Text size="xs" fw={600}>
            {label}
          </Text>
          {found && <FileControls file={found} />}
        </Group>
        <Text size="xs" style={{ overflowWrap: 'anywhere' }}>
          {file.path}
        </Text>
        {found && (
          <Text size="xs" c="dimmed">
            {[
              found.audio_codec?.toUpperCase(),
              found.lossless ? 'lossless' : null,
              found.duration_seconds === null ? null : duration(found.duration_seconds),
            ]
              .filter(Boolean)
              .join(' · ')}
          </Text>
        )}
        {found &&
          (['artist', 'title', 'album'] as const).map((field) => (
            <Text key={field} size="xs" c="dimmed" style={{ overflowWrap: 'anywhere' }}>
              {fieldLabel(field)}: {found[field] ?? 'empty'}
            </Text>
          ))}
        {detail.error && (
          <Text size="xs" c="red">
            {detail.error.message}
          </Text>
        )}
      </Stack>
    </Card>
  );
}

function duration(seconds: number): string {
  const whole = Math.round(seconds);
  return `${Math.floor(whole / 60)}:${String(whole % 60).padStart(2, '0')}`;
}

function Related({
  title,
  rows,
  onOpen,
}: {
  title: string;
  rows: ProposalDetail['predecessors'];
  onOpen: (id: string) => void;
}) {
  if (rows.length === 0) return null;
  return (
    <Section title={title}>
      {rows.map((row) => (
        <Card key={row.id} withBorder radius="md" padding="sm">
          <Group justify="space-between" wrap="nowrap" align="flex-start">
            <Stack gap={2} style={{ minWidth: 0 }}>
              <Text size="sm">{TYPE_LABEL[row.type]}</Text>
              <Text size="xs" style={{ overflowWrap: 'anywhere' }}>
                {row.target_path}
              </Text>
              <ChangeSummary type={row.type} changes={row.changes} />
            </Stack>
            <Button size="compact-xs" variant="light" onClick={() => onOpen(row.id)}>
              Open
            </Button>
          </Group>
        </Card>
      ))}
    </Section>
  );
}

function CompetingText({ other }: { other: CompetingProposal }) {
  return (
    <Stack gap={0}>
      <Text size="xs" style={{ overflowWrap: 'anywhere' }}>
        {TYPE_LABEL[other.type]}: {other.target_path}
      </Text>
      <ChangeSummary type={other.type} changes={other.changes} keptPath={other.counterpart_path} />
    </Stack>
  );
}

function Conflicts({ data, onOpen }: { data: ProposalDetail; onOpen: (id: string) => void }) {
  if (data.conflicts.length === 0) return null;
  return (
    <Section title="Competing proposals">
      {data.conflicts.map((conflict) => (
        <Stack key={conflict.key} gap="xs">
          <Text size="sm">{conflict.message}</Text>
          {conflict.competing
            .filter((other) => !other.is_this)
            .map((other) => (
              <Card key={other.id} withBorder radius="md" padding="sm">
                <Group justify="space-between" wrap="nowrap" align="flex-start">
                  <Stack gap={4} style={{ minWidth: 0 }} align="flex-start">
                    <Group gap={4}>
                      <DecisionBadge decision={other.decision} />
                      {!other.opposes && (
                        <Badge size="sm" variant="outline" color="gray">
                          Agrees with this one
                        </Badge>
                      )}
                    </Group>
                    <CompetingText other={other} />
                  </Stack>
                  <Button size="compact-xs" variant="light" onClick={() => onOpen(other.id)}>
                    Open
                  </Button>
                </Group>
              </Card>
            ))}
        </Stack>
      ))}
    </Section>
  );
}

function History({ data }: { data: ProposalDetail }) {
  return (
    <>
      <Section title="Decision history">
        {data.decision_history.length === 0 && (
          <Text size="sm" c="dimmed">
            No decision yet.
          </Text>
        )}
        {data.decision_history.map((row) => (
          <Text key={row.id} size="xs">
            {describeDecision(row)}
          </Text>
        ))}
      </Section>
      {data.previous_decisions.length > 0 && (
        <Section title="Decisions on earlier versions of this proposal">
          {data.previous_decisions.map((row) => (
            <Stack key={row.id} gap={0}>
              <Text size="xs" c="dimmed">
                {describeDecision(row)}
              </Text>
              <ChangeSummary type={data.type} changes={row.changes} />
            </Stack>
          ))}
        </Section>
      )}
    </>
  );
}
