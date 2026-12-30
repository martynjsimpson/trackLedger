import { useEffect, useRef, useState } from 'react';
import {
  Alert, Badge, Button, Card, Checkbox, Group, Loader, NativeSelect, Pagination, Progress,
  Stack, Table, Text, Title, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, isTerminal, type ActionType, type BulkSelection, type BulkVerb, type Confidence,
  type DecisionPreview, type EvidenceClass, type Job, type ProposalFilter, type ProposalGroupBy,
  type ProposalStage, type ProposalSummary, type Verdict, type WorkspaceTarget,
} from '../api';
import type { CatalogueTarget } from './CataloguePage';
import { BulkDecisionModal } from '../components/BulkDecisionModal';
import { ProposalDrawer } from '../components/ProposalDrawer';
import { VIEW_LABEL } from '../components/projection';
import { ResetFiltersButton } from '../components/ResetFiltersButton';
import { SortableHeader, useTableSort } from '../components/SortableHeader';
import {
  ChangeSummary, CONFIDENCE_CLASSES, CONFIDENCE_LABEL, DecisionBadge, EVIDENCE_LABEL, fieldLabel,
  TYPE_LABEL,
} from '../components/proposalText';

type Status = 'undecided' | 'approved' | 'rejected' | 'stale' | 'any';

interface Filters {
  status: Status;
  type: ActionType | '';
  evidence: EvidenceClass | '';
  confidence: Confidence | '';
  facet: string;
  conflict: '' | 'true' | 'false';
  attention: Attention | '';
}

const UNFILTERED: Filters = {
  status: 'undecided',
  type: '',
  evidence: '',
  confidence: '',
  facet: '',
  conflict: '',
  attention: '',
};

const STATUS_LABEL: Record<Status, string> = {
  undecided: 'Undecided',
  approved: 'Approved',
  rejected: 'Rejected',
  stale: 'Out of date',
  any: 'Any',
};

type Attention = ProposalStage | 'needs_revalidation' | 'approval_ended' | 'waiting';

const ATTENTION_LABEL: Record<Attention, string> = {
  ready_to_approve: 'Ready to approve together',
  to_check: 'Measured values to check',
  needs_choice: 'Contradicting each other',
  approved_ready: 'Approved and ready',
  held_up: 'Cannot go ahead yet',
  needs_revalidation: 'Needs revalidation',
  approval_ended: 'Approval ended',
  waiting: 'Waiting on another decision',
};

/** The status each of these is listed under. A held-up proposal can carry any decision. */
const ATTENTION_STATUS: Record<Attention, Status> = {
  ready_to_approve: 'undecided',
  to_check: 'undecided',
  needs_choice: 'undecided',
  approved_ready: 'approved',
  held_up: 'any',
  needs_revalidation: 'approved',
  approval_ended: 'undecided',
  waiting: 'approved',
};

/** The part of a list or bulk request that narrows to one of the above. */
const attentionQuery = (attention: Attention | '') => {
  switch (attention) {
    case '':
      return {};
    case 'needs_revalidation':
    case 'approval_ended':
    case 'waiting':
      return { [attention]: true };
    default:
      return { stage: attention };
  }
};

/** The filters another page asked this one to open with. */
function startingFilters(initial: WorkspaceTarget['filters']): Filters {
  const stage = String(initial.stage ?? '');
  const kind = String(initial.type ?? '');
  const from: Filters = Object.hasOwn(TYPE_LABEL, kind)
    ? { ...UNFILTERED, type: kind as ActionType }
    : UNFILTERED;
  if (Object.hasOwn(ATTENTION_LABEL, stage)) {
    const attention = stage as Attention;
    return { ...from, attention, status: ATTENTION_STATUS[attention] };
  }
  if (String(initial.has_conflict) === 'true') {
    return { ...from, status: 'approved', conflict: 'true' };
  }
  return from;
}

const FACETS = [
  'state', 'release', 'artwork', 'credit', 'artist', 'title', 'genre', 'bpm', 'musical_key', 'comment',
  'path',
];

const facetLabel = (value: string) => {
  if (value === 'state') return 'Whether a copy stays';
  // A chosen artist name can change a credit too, so it is not only tidying.
  return fieldLabel(value);
};

const CONFLICT_WORDS: Record<string, string> = {
  competing_values: 'would set the same thing on a file differently',
  competing_survivors: 'would set a file aside while keeping different copies',
  retained_file_removed: 'would set aside a copy another one relies on keeping',
  edit_target_removed: 'would change a file another one sets aside',
  unrelated_release_details: 'fill release details that may come from different releases',
};

const CHANGED_WORDS: Record<string, string> = {
  scan: 'a scan found changed files',
  analysis: 'the library was analysed again',
  decisions: 'you made or withdrew decisions or answers',
  policy: 'the rules changed',
  evaluator: 'an upgrade changed how proposals are worked out',
  measurements: 'tempo or key was measured',
};

const options = (labels: Record<string, string>, all: string) => [
  { value: '', label: all },
  ...Object.entries(labels).map(([value, label]) => ({ value, label })),
];

function toQuery(filters: Filters): ProposalFilter {
  return {
    status: filters.status === 'stale' ? 'stale' : 'proposed',
    decision: filters.status === 'stale' || filters.status === 'any' ? undefined : filters.status,
    type: filters.type,
    evidence_class: filters.evidence,
    confidence: filters.confidence,
    facet: filters.facet,
    has_conflict: filters.conflict === '' ? undefined : filters.conflict === 'true',
    ...attentionQuery(filters.attention),
  };
}

const LAPSED_WORDS =
  'Something these approvals rest on has changed, so they are left out of the approved view. Simulate again: an approval counts again if the same change is still proposed.';

const DATA_KEYS = [
  'proposals', 'proposal-groups', 'proposal-summary', 'simulation', 'proposal',
  'projection', 'file-projection', 'files', 'file', 'batch',
];

export function ProposalsPage({
  onOpenCatalogue,
  onOpenBatch,
  onOpenNaming,
  onOpenMetadata,
  initialFilters = {},
}: {
  onOpenCatalogue?: (target: CatalogueTarget) => void;
  onOpenBatch?: () => void;
  onOpenNaming?: () => void;
  onOpenMetadata?: (fileId: string) => void;
  initialFilters?: WorkspaceTarget['filters'];
}) {
  const client = useQueryClient();
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: 2000,
    select: (data) =>
      data.jobs.filter((job) => ['policy_simulation', 'move_planning'].includes(job.kind)),
  });
  const running = jobs.data?.find(
    (job) => job.kind === 'policy_simulation' && !isTerminal(job.state),
  );
  const refresh = () => {
    for (const key of DATA_KEYS) void client.invalidateQueries({ queryKey: [key] });
  };
  // A simulation or a move planning starting or finishing changes everything on this page.
  const signature = jobs.data?.map((job) => `${job.job_id}:${job.state}`).join() ?? '';
  useEffect(() => {
    for (const key of DATA_KEYS) void client.invalidateQueries({ queryKey: [key] });
  }, [signature, client]);

  const summary = useQuery({ queryKey: ['proposal-summary'], queryFn: api.proposalSummary });
  const latest = useQuery({ queryKey: ['simulation'], queryFn: api.latestSimulation });
  const start = useMutation({
    mutationFn: api.startSimulation,
    onSettled: () => {
      void client.invalidateQueries({ queryKey: ['jobs'] });
      refresh();
    },
  });
  const cancel = useMutation({
    mutationFn: api.cancelJob,
    onSettled: () => client.invalidateQueries({ queryKey: ['jobs'] }),
  });

  const simulate = () => start.mutate();
  const data = summary.data;
  const lastRun = latest.data?.simulations[0];
  const simulated = !!data?.last_run;
  const moves = data?.moves.proposed ?? 0;
  const approved = data ? data.by_decision.approved + data.moves.approved : 0;
  const busy = start.isPending || running !== undefined;
  const failure = summary.error ?? latest.error ?? start.error ?? cancel.error;

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-start">
        <Stack gap={2}>
          <Title order={2}>Proposals</Title>
          <Text size="sm" c="dimmed">
            Changes TrackLedger suggests, for you to approve or reject.
          </Text>
        </Stack>
        {simulated && (
          <Button loading={start.isPending} disabled={busy} onClick={simulate}>
            Simulate again
          </Button>
        )}
      </Group>

      {failure && <Alert color="red">{failure.message}</Alert>}
      {running && (
        <Running
          job={running}
          onCancel={() => cancel.mutate(running.job_id)}
          cancelling={cancel.isPending}
        />
      )}
      {!running && (lastRun?.status === 'failed' || lastRun?.status === 'cancelled') && (
        <Alert
          color={lastRun.status === 'failed' ? 'red' : 'yellow'}
          title={
            lastRun.status === 'failed'
              ? 'The last simulation failed'
              : 'The last simulation was cancelled'
          }
        >
          {lastRun.error && <Text size="sm">{lastRun.error}</Text>}
          <Text size="sm">
            {simulated ? 'The previous result still stands.' : 'There are no proposals yet.'}
          </Text>
        </Alert>
      )}

      {approved > 0 && onOpenBatch && (
        <Group gap="xs">
          <Text size="sm">
            {approved.toLocaleString()} approved. Next, review and confirm them in
            a batch.
          </Text>
          <Button size="compact-sm" variant="light" onClick={onOpenBatch}>
            Go to Batch
          </Button>
        </Group>
      )}

      {summary.isPending && <Loader size="sm" />}
      {data && !simulated && !running && (
        <Card withBorder radius="md" padding="lg">
          <Stack gap="sm" align="flex-start">
            <Title order={4}>Nothing simulated yet</Title>
            <Text size="sm">
              A simulation works through your duplicate results and rules and lists what it would
              change: copies to set aside, and missing tags and artwork to fill in. It changes no
              files.
            </Text>
            <Button loading={start.isPending} onClick={simulate}>
              Start simulation
            </Button>
          </Stack>
        </Card>
      )}

      {data && (simulated || moves > 0) && (
        <Review
          summary={data}
          busy={busy}
          onSimulate={simulate}
          onChanged={refresh}
          onOpenCatalogue={onOpenCatalogue}
          onOpenNaming={onOpenNaming}
          onOpenMetadata={onOpenMetadata}
          initialFilters={initialFilters}
          inputsChanged={running ? [] : data.inputs_changed}
          starting={start.isPending}
        />
      )}
    </Stack>
  );
}

function Running({
  job,
  onCancel,
  cancelling,
}: {
  job: Job;
  onCancel: () => void;
  cancelling: boolean;
}) {
  const { current, total, stage } = job.progress;
  const stopping = job.state === 'cancel_requested';
  return (
    <Alert
      color="blue"
      title={job.state === 'queued' ? 'Simulation is waiting to start' : 'Simulating'}
    >
      <Stack gap="xs" align="flex-start">
        <Progress
          w="100%"
          aria-label="Simulation progress"
          value={total && current !== null ? Math.min(100, (100 * current) / total) : 100}
          animated={!total}
        />
        <Text size="sm">
          {total
            ? `${(current ?? 0).toLocaleString()} of ${total.toLocaleString()} files`
            : (stage ?? 'Starting')}
        </Text>
        <Button
          size="compact-sm"
          variant="default"
          loading={cancelling}
          disabled={stopping}
          onClick={onCancel}
        >
          {stopping ? 'Cancelling' : 'Cancel simulation'}
        </Button>
      </Stack>
    </Alert>
  );
}

/** Moves are planned in Naming and listed apart from everything a simulation proposes. */
function Moves({
  moves,
  onShowMoves,
}: {
  moves: ProposalSummary['moves'];
  onShowMoves: () => void;
}) {
  if (moves.proposed === 0) {
    return <Text size="sm">No moves are planned. Plan them in Naming.</Text>;
  }
  return (
    <Group gap="xs">
      <Text size="sm">
        Moves are listed separately: {moves.proposed.toLocaleString()} planned,{' '}
        {moves.approved.toLocaleString()} approved.
      </Text>
      <Button size="compact-sm" variant="light" onClick={onShowMoves}>
        Show moves
      </Button>
    </Group>
  );
}

function RunSummary({
  summary,
  onShowConflicts,
  onShowMoves,
  onOpenNaming,
}: {
  summary: ProposalSummary;
  onShowConflicts: () => void;
  onShowMoves: () => void;
  onOpenNaming?: () => void;
}) {
  const run = summary.last_run;
  if (!run) return null;
  const conflicts = Object.entries(summary.conflicts).filter(([, n]) => n > 0);
  const by = summary.by_decision;
  const ended = run.counters.approvals_ended ?? 0;
  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="xs" align="flex-start">
        <Title order={5}>Last simulation</Title>
        <Text size="sm">
          {run.finished_at && `Finished ${new Date(run.finished_at).toLocaleString()}. `}
          {summary.by_status.proposed.toLocaleString()} proposals covering{' '}
          {summary.files_affected.toLocaleString()} files. {by.approved.toLocaleString()} approved,{' '}
          {by.rejected.toLocaleString()} rejected, {by.undecided.toLocaleString()} undecided.
        </Text>
        <Moves moves={summary.moves} onShowMoves={onShowMoves} />
        {onOpenNaming && (
          <Button size="compact-sm" variant="subtle" onClick={onOpenNaming}>
            See how files would be named in Naming
          </Button>
        )}
        {ended > 0 && (
          <Text size="sm">
            {ended.toLocaleString()} earlier approvals ended because their proposals changed.
          </Text>
        )}
        {conflicts.length > 0 && (
          <Stack gap={4} align="flex-start">
            <Text size="sm" fw={600}>
              Conflicts for you to settle
            </Text>
            {conflicts.map(([kind, n]) => (
              <Text key={kind} size="sm">
                {n.toLocaleString()} {n === 1 ? 'case' : 'cases'} where proposals{' '}
                {CONFLICT_WORDS[kind] ?? 'disagree'}.
              </Text>
            ))}
            <Button size="compact-sm" variant="light" onClick={onShowConflicts}>
              Show conflicting proposals
            </Button>
          </Stack>
        )}
        {summary.contested > 0 && (
          <Text size="sm">Approved proposals now contradicted: {summary.contested}.</Text>
        )}
        {run.held.length > 0 && (
          <details style={{ maxWidth: '100%' }}>
            <summary style={{ cursor: 'pointer' }}>
              <Text span size="sm" fw={600}>
                Held back: {run.counters.sets_held.toLocaleString()} sets of copies, and why
              </Text>
            </summary>
            <Stack gap={4} mt="xs">
              {run.held.map((held) => (
                <Text key={held.reason} size="sm">
                  {held.count.toLocaleString()}: {held.message}
                </Text>
              ))}
            </Stack>
          </details>
        )}
      </Stack>
    </Card>
  );
}

function Review({
  summary,
  busy,
  onSimulate,
  onChanged,
  onOpenCatalogue,
  onOpenNaming,
  onOpenMetadata,
  initialFilters,
  inputsChanged,
  starting,
}: {
  summary: ProposalSummary;
  busy: boolean;
  onSimulate: () => void;
  onChanged: () => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
  onOpenNaming?: () => void;
  onOpenMetadata?: (fileId: string) => void;
  initialFilters: WorkspaceTarget['filters'];
  /** What has changed since the simulation; empty while another is running. */
  inputsChanged: string[];
  starting: boolean;
}) {
  const [filters, setFilters] = useState<Filters>(() => startingFilters(initialFilters));
  const [groupBy, setGroupBy] = useState<ProposalGroupBy | ''>('');
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(() =>
    typeof initialFilters.proposal === 'string' ? initialFilters.proposal : null,
  );
  const sorting = useTableSort({ initial: 'path', onSortChange: () => setPage(1) });

  const change = (next: Partial<Filters>) => {
    setFilters((current) => {
      const merged = { ...current, ...next };
      if (next.attention) merged.status = ATTENTION_STATUS[next.attention];
      else if (next.status && next.attention === undefined) merged.attention = '';
      return merged;
    });
    setPage(1);
  };
  const listTop = useRef<HTMLDivElement>(null);
  /** For the buttons above the list: they are a screen or more away from what they change. */
  const show = (next: Partial<Filters>) => {
    change({ ...UNFILTERED, ...next });
    setGroupBy('');
    listTop.current?.scrollIntoView?.({ block: 'start' });
  };
  const showOnly = (attention: Attention) => show({ attention });
  const filtered = JSON.stringify(filters) !== JSON.stringify(UNFILTERED);

  const list = useQuery({
    queryKey: ['proposals', filters, sorting.sort, sorting.descending, page],
    queryFn: () =>
      api.proposals({
        ...toQuery(filters),
        sort: sorting.sort,
        direction: sorting.descending ? 'desc' : 'asc',
        page,
        page_size: 50,
      }),
    enabled: groupBy === '',
  });
  const groups = useQuery({
    queryKey: ['proposal-groups', groupBy, filters],
    queryFn: () => api.proposalGroups(groupBy || 'type', toQuery(filters)),
    enabled: groupBy !== '',
  });

  // Deciding the last row of the last page would otherwise leave an empty page.
  const pages = list.data?.pages;
  if (pages !== undefined && pages > 0 && page > pages) setPage(pages);

  // The interface's own words where it has them; the server's label otherwise.
  const groupLabel = (key: string, label: string) => {
    const known: Record<string, string> | undefined =
      groupBy === 'type'
        ? TYPE_LABEL
        : groupBy === 'evidence_class'
          ? EVIDENCE_LABEL
          : groupBy === 'confidence'
            ? CONFIDENCE_LABEL
            : groupBy === 'status'
              ? STATUS_LABEL
              : undefined;
    if (groupBy === 'facet') return facetLabel(key);
    return known?.[key] ?? label;
  };

  const openGroup = (key: string) => {
    if (groupBy === 'type') change({ type: key as ActionType });
    if (groupBy === 'evidence_class') change({ evidence: key as EvidenceClass });
    if (groupBy === 'confidence') change({ confidence: key as Confidence });
    if (groupBy === 'status') change({ status: key as Status });
    if (groupBy === 'facet') change({ facet: key });
    setGroupBy('');
  };

  const lapsed = summary.needs_revalidation;
  const lapsedMoves = summary.moves.lapsed;
  // Any status, so that the list matches the number of planned moves beside the button.
  const showMoves = () => show({ type: 'move_file', status: 'any' });
  const showLapsed = (
    <Button size="compact-sm" variant="default" onClick={() => showOnly('needs_revalidation')}>
      Show which need revalidation
    </Button>
  );

  return (
    <>
      {inputsChanged.length > 0 && (
        <Alert color="yellow" title="These proposals may be behind">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">
              Since the last simulation,{' '}
              {inputsChanged.map((key) => CHANGED_WORDS[key] ?? key).join(', and ')}.
              {(inputsChanged.includes('evaluator') || inputsChanged.includes('policy')) &&
                ' Existing proposals cannot be approved until you simulate again.'}
            </Text>
            {lapsed > 0 && (
              <Text size="sm">
                {lapsed === 1
                  ? '1 approval needs revalidation.'
                  : `${lapsed.toLocaleString()} approvals need revalidation.`}{' '}
                {LAPSED_WORDS}
              </Text>
            )}
            <Group gap="xs">
              <Button size="compact-sm" loading={starting} disabled={busy} onClick={onSimulate}>
                Simulate now
              </Button>
              {lapsed > 0 && showLapsed}
            </Group>
          </Stack>
        </Alert>
      )}

      {lapsed > 0 && inputsChanged.length === 0 && (
        <Alert
          color="yellow"
          title={
            lapsed === 1
              ? '1 approval needs revalidation'
              : `${lapsed.toLocaleString()} approvals need revalidation`
          }
        >
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{LAPSED_WORDS}</Text>
            <Group gap="xs">
              <Button size="compact-sm" disabled={busy} onClick={onSimulate}>
                Simulate again
              </Button>
              {showLapsed}
            </Group>
          </Stack>
        </Alert>
      )}
      {summary.approval_ended > 0 && (
        <Alert color="yellow" title="Some earlier approvals ended">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">
              {summary.approval_ended === 1
                ? '1 proposal replaces one you had approved. It waits for your decision.'
                : `${summary.approval_ended.toLocaleString()} proposals replace ones you had approved. They wait for your decision.`}
            </Text>
            <Button size="compact-sm" variant="default" onClick={() => showOnly('approval_ended')}>
              Show them
            </Button>
          </Stack>
        </Alert>
      )}

      {lapsedMoves > 0 && (
        <Alert
          color="yellow"
          title={
            lapsedMoves === 1
              ? '1 approved move no longer counts'
              : `${lapsedMoves.toLocaleString()} approved moves no longer count`
          }
        >
          <Stack gap="xs" align="flex-start">
            <Text size="sm">
              Something they rest on has changed. Preview and plan again: an approval counts again
              if the move is the same.
            </Text>
            {onOpenNaming && (
              <Button size="compact-sm" onClick={onOpenNaming}>
                Go to Naming
              </Button>
            )}
          </Stack>
        </Alert>
      )}

      {summary.last_run ? (
        <>
          <RunSummary
            summary={summary}
            onOpenNaming={onOpenNaming}
            onShowMoves={showMoves}
            onShowConflicts={() => show({ conflict: 'true' })}
          />
          <WhatWouldChange onOpenCatalogue={onOpenCatalogue} />
        </>
      ) : (
        <Moves moves={summary.moves} onShowMoves={showMoves} />
      )}

      <Group gap="sm" align="flex-end" ref={listTop} style={{ scrollMarginTop: 72 }}>
        <NativeSelect
          label="Status"
          value={filters.status}
          onChange={(e) => change({ status: e.currentTarget.value as Status })}
          data={Object.entries(STATUS_LABEL).map(([value, label]) => ({ value, label }))}
        />
        <NativeSelect
          label="Kind of change"
          value={filters.type}
          onChange={(e) => change({ type: e.currentTarget.value as ActionType | '' })}
          data={options(TYPE_LABEL, 'All except moves')}
        />
        <NativeSelect
          label="Evidence"
          value={filters.evidence}
          onChange={(e) => change({ evidence: e.currentTarget.value as EvidenceClass | '' })}
          data={options(EVIDENCE_LABEL, 'Any evidence')}
        />
        <NativeSelect
          label="Confidence"
          value={filters.confidence}
          onChange={(e) => change({ confidence: e.currentTarget.value as Confidence | '' })}
          data={options(CONFIDENCE_LABEL, 'Any confidence')}
        />
        <NativeSelect
          label="What it changes"
          value={filters.facet}
          onChange={(e) => change({ facet: e.currentTarget.value })}
          data={[
            { value: '', label: 'Anything' },
            ...FACETS.map((value) => ({ value, label: facetLabel(value) })),
          ]}
        />
        <NativeSelect
          label="Conflicts"
          value={filters.conflict}
          onChange={(e) => change({ conflict: e.currentTarget.value as Filters['conflict'] })}
          data={[
            { value: '', label: 'All' },
            { value: 'true', label: 'Conflicting only' },
            { value: 'false', label: 'Without conflicts' },
          ]}
        />
        <NativeSelect
          label="Needing attention"
          value={filters.attention}
          onChange={(e) => change({ attention: e.currentTarget.value as Attention | '' })}
          data={options(ATTENTION_LABEL, 'Everything')}
        />
        <NativeSelect
          label="Group by"
          value={groupBy}
          onChange={(e) => setGroupBy(e.currentTarget.value as ProposalGroupBy | '')}
          data={[
            { value: '', label: 'No grouping' },
            { value: 'type', label: 'Kind of change' },
            { value: 'evidence_class', label: 'Evidence' },
            { value: 'confidence', label: 'Confidence' },
            { value: 'status', label: 'Status' },
            { value: 'facet', label: 'What it changes' },
          ]}
        />
        <ResetFiltersButton filtered={filtered} onReset={() => change(UNFILTERED)} />
      </Group>

      {/* Keyed on the filters so ticked evidence never outlives the view it was ticked in. */}
      <Bulk key={JSON.stringify(filters)} filters={filters} onChanged={onChanged} />

      {groupBy !== '' && (
        <>
          {groups.isPending && <Loader size="sm" />}
          {groups.error && <Alert color="red">{groups.error.message}</Alert>}
          {groups.data && (
            <Card withBorder radius="md" padding={0}>
              <Table.ScrollContainer minWidth={420}>
                <Table>
                  <Table.Thead>
                    <Table.Tr>
                      <Table.Th>Group</Table.Th>
                      <Table.Th>Proposals</Table.Th>
                      <Table.Th>Files</Table.Th>
                      <Table.Th>Conflicting</Table.Th>
                    </Table.Tr>
                  </Table.Thead>
                  <Table.Tbody>
                    {groups.data.groups.map((group) => (
                      <Table.Tr key={group.key}>
                        <Table.Td>
                          <Button
                            variant="subtle"
                            size="compact-sm"
                            onClick={() => openGroup(group.key)}
                          >
                            {groupLabel(group.key, group.label)}
                          </Button>
                        </Table.Td>
                        <Table.Td>{group.count.toLocaleString()}</Table.Td>
                        <Table.Td>{group.files_affected.toLocaleString()}</Table.Td>
                        <Table.Td>{group.conflicting.toLocaleString()}</Table.Td>
                      </Table.Tr>
                    ))}
                  </Table.Tbody>
                </Table>
              </Table.ScrollContainer>
              {groups.data.groups.length === 0 && (
                <Text p="lg" c="dimmed" ta="center" size="sm">
                  No proposals match.
                </Text>
              )}
            </Card>
          )}
        </>
      )}

      {groupBy === '' && (
        <>
          {list.isPending && <Loader size="sm" />}
          {list.error && <Alert color="red">{list.error.message}</Alert>}
          {list.data && (
            <Card withBorder radius="md" padding={0}>
              {list.data.actions.length > 0 && (
                <Table.ScrollContainer minWidth={820}>
                  <Table highlightOnHover verticalSpacing="sm">
                    <Table.Thead>
                      <Table.Tr>
                        <SortableHeader column="path" label="File" sorting={sorting} />
                        <SortableHeader column="type" label="Change" sorting={sorting} />
                        <Table.Th>Evidence</Table.Th>
                        <Table.Th>Decision</Table.Th>
                      </Table.Tr>
                    </Table.Thead>
                    <Table.Tbody>
                      {list.data.actions.map((row) => (
                        <Table.Tr key={row.id}>
                          <Table.Td w="30%">
                            <UnstyledButton
                              onClick={() => setOpen(row.id)}
                              aria-label={`Review ${row.target.path}`}
                            >
                              <Text size="sm" c="indigo.3" style={{ wordBreak: 'break-word' }}>
                                {row.target.path}
                              </Text>
                            </UnstyledButton>
                          </Table.Td>
                          <Table.Td w="32%">
                            <Text size="xs" fw={600}>
                              {TYPE_LABEL[row.type]}
                            </Text>
                            <ChangeSummary
                              type={row.type}
                              changes={row.changes}
                              keptPath={row.counterpart.path}
                            />
                          </Table.Td>
                          <Table.Td>
                            <Text size="xs">{EVIDENCE_LABEL[row.evidence_class]}</Text>
                            <Text size="xs" c="dimmed">
                              Confidence: {CONFIDENCE_LABEL[row.confidence]}
                            </Text>
                          </Table.Td>
                          <Table.Td>
                            <Stack gap={4} align="flex-start">
                              <DecisionBadge
                                decision={row.decision}
                                stale={row.status === 'stale'}
                              />
                              {(row.conflict_count > 0 || row.contested) && (
                                <Badge size="sm" variant="light" color="orange">
                                  {row.contested ? 'Now contradicted' : 'Conflicts'}
                                </Badge>
                              )}
                              {row.needs_revalidation && (
                                <Badge size="sm" variant="light" color="yellow">
                                  Needs revalidation
                                </Badge>
                              )}
                              {row.blocked && row.status === 'proposed' && (
                                <Text size="xs" c="yellow">
                                  {row.blocked_message}
                                </Text>
                              )}
                              {row.decision?.verdict === 'approved' && row.waiting_count > 0 ? (
                                <Text size="xs">
                                  Waiting on {row.waiting_count} other{' '}
                                  {row.waiting_count === 1 ? 'decision' : 'decisions'}
                                </Text>
                              ) : (
                                row.undecided_dependency_count > 0 && (
                                  <Text size="xs" c="dimmed">
                                    Waits on {row.undecided_dependency_count} undecided
                                  </Text>
                                )
                              )}
                            </Stack>
                          </Table.Td>
                        </Table.Tr>
                      ))}
                    </Table.Tbody>
                  </Table>
                </Table.ScrollContainer>
              )}
              {list.data.actions.length === 0 && (
                <Text p="lg" c="dimmed" ta="center" size="sm">
                  {summary.last_run &&
                  filters.type !== 'move_file' &&
                  summary.by_status.proposed === 0 &&
                  summary.by_status.stale === 0
                    ? 'The last simulation found nothing to propose.'
                    : 'No proposals match.'}
                </Text>
              )}
            </Card>
          )}
          {list.data && (
            <Group justify="space-between">
              <Text size="xs" c="dimmed">
                {list.data.total.toLocaleString()}{' '}
                {list.data.total === 1 ? 'proposal' : 'proposals'}
              </Text>
              {list.data.pages > 1 && (
                <Pagination
                  size="sm"
                  total={list.data.pages}
                  value={page}
                  onChange={setPage}
                  getControlProps={(control) => ({ 'aria-label': control })}
                />
              )}
            </Group>
          )}
        </>
      )}

      <ProposalDrawer
        id={open}
        onOpen={setOpen}
        onClose={() => setOpen(null)}
        onChanged={onChanged}
        onSimulate={() => {
          setOpen(null);
          onSimulate();
        }}
        onOpenNaming={onOpenNaming}
        onOpenMetadata={onOpenMetadata}
      />
    </>
  );
}

/** The library as it is beside both projections, with what each one leaves out. */
function WhatWouldChange({
  onOpenCatalogue,
}: {
  onOpenCatalogue?: (target: CatalogueTarget) => void;
}) {
  const { data, error } = useQuery({ queryKey: ['projection'], queryFn: api.libraryProjection });
  const views = ['observed', 'approved', 'all_proposed'] as const;
  const n = (value: number) => value.toLocaleString();
  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="xs">
        <Title order={5}>What this would change</Title>
        {error && <Alert color="red">{error.message}</Alert>}
        {data && (
          <>
            <Text size="sm">
              The last two columns are projected. Your files have not changed.
            </Text>
            <Table.ScrollContainer minWidth={300}>
              <Table verticalSpacing={4} horizontalSpacing={6}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Files</Table.Th>
                    {views.map((view) => (
                      <Table.Th key={view}>{VIEW_LABEL[view]}</Table.Th>
                    ))}
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {data.metrics.map((metric) => {
                    // Only where the catalogue can list exactly the files counted.
                    const target: CatalogueTarget | null =
                      metric.key === 'set_aside'
                        ? { state: 'quarantined' }
                        : metric.filter
                          ? { issue: metric.filter }
                          : null;
                    return (
                      <Table.Tr key={metric.key}>
                        <Table.Td>{metric.label}</Table.Td>
                        {views.map((view) => (
                          <Table.Td key={view}>
                            {target && onOpenCatalogue ? (
                              <Button
                                variant="subtle"
                                size="compact-sm"
                                aria-label={`${metric.label}, ${VIEW_LABEL[view].toLowerCase()}: ${n(metric[view])}`}
                                onClick={() => onOpenCatalogue({ ...target, view })}
                              >
                                {n(metric[view])}
                              </Button>
                            ) : (
                              // Padded like the linked numbers, so the column lines up.
                              <Text span inherit px={9}>
                                {n(metric[view])}
                              </Text>
                            )}
                          </Table.Td>
                        ))}
                      </Table.Tr>
                    );
                  })}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            <Text size="sm">
              <b>{VIEW_LABEL.approved}:</b> {n(data.approved.applied)} included, covering{' '}
              {n(data.approved.files_affected)} files. Left out: {n(data.approved.needs_revalidation)}{' '}
              needing revalidation, {n(data.approved.contested)} contradicted by another proposal.
              Included but waiting on another decision: {n(data.approved.waiting)}.
            </Text>
            <Text size="sm">
              <b>{VIEW_LABEL.all_proposed}:</b> {n(data.all_proposed.applied)} included, covering{' '}
              {n(data.all_proposed.files_affected)} files. Left out:{' '}
              {n(data.all_proposed.out_of_date)} out of date, {n(data.all_proposed.conflicting)}{' '}
              conflicting, {n(data.rejected)} rejected.
            </Text>
          </>
        )}
      </Stack>
    </Card>
  );
}

/** Chooses a scope and asks the server for the exact list it covers. */
function Bulk({ filters, onChanged }: { filters: Filters; onChanged: () => void }) {
  const every = Object.keys(EVIDENCE_LABEL) as EvidenceClass[];
  // A move has one kind of evidence, and nothing else has it.
  const allowed = every.filter(
    (value) =>
      (value === 'path_template') === (filters.type === 'move_file') &&
      (filters.evidence === '' || filters.evidence === value) &&
      (filters.confidence === '' || CONFIDENCE_CLASSES[filters.confidence].includes(value)),
  );
  // A narrowed view starts ticked; an unnarrowed one makes the owner choose.
  const [picked, setPicked] = useState<EvidenceClass[]>(
    filters.evidence || filters.confidence ? allowed : [],
  );
  const [preview, setPreview] = useState<DecisionPreview | null>(null);
  const make = useMutation({ mutationFn: api.previewDecisions, onSuccess: setPreview });
  const ready = filters.type !== '' && picked.length > 0;
  const stale = filters.status === 'stale';

  const ask = (verb: BulkVerb, decision?: Verdict) => {
    if (filters.type === '') return;
    const selection: BulkSelection = {
      verb,
      type: filters.type,
      evidence_classes: picked,
      decision,
      facet: filters.facet || undefined,
      has_conflict: filters.conflict === '' ? undefined : filters.conflict === 'true',
      ...attentionQuery(filters.attention),
    };
    make.mutate(selection);
  };

  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="xs">
        <Title order={5}>Decide many at once</Title>
        <Text size="sm" c="dimmed">
          Choose one kind of change above and the evidence to include. You see the exact list
          before anything is recorded.
        </Text>
        <Checkbox.Group
          label="Evidence to include"
          value={picked}
          onChange={(value) => setPicked(every.filter((v) => value.includes(v)))}
        >
          <Group gap="md" mt={6}>
            {allowed.map((value) => (
              <Checkbox key={value} value={value} label={EVIDENCE_LABEL[value]} />
            ))}
          </Group>
        </Checkbox.Group>
        {allowed.length === 0 && (
          <Text size="sm">The evidence and confidence filters exclude each other.</Text>
        )}
        <Group gap="sm">
          <Button
            color="teal"
            disabled={!ready || stale || make.isPending}
            onClick={() => ask('approve')}
          >
            Approve…
          </Button>
          <Button
            color="red"
            variant="light"
            disabled={!ready || stale || make.isPending}
            onClick={() => ask('reject')}
          >
            Reject…
          </Button>
          <Button
            variant="default"
            disabled={!ready || make.isPending}
            onClick={() => ask('revoke', 'approved')}
          >
            Revoke approvals…
          </Button>
          <Button
            variant="default"
            disabled={!ready || make.isPending}
            onClick={() => ask('revoke', 'rejected')}
          >
            Revoke rejections…
          </Button>
        </Group>
        {!ready && (
          <Text size="sm">
            {filters.type === '' && picked.length === 0
              ? 'To use these, choose a kind of change and tick at least one evidence type.'
              : filters.type === ''
                ? 'To use these, choose a kind of change.'
                : 'To use these, tick at least one evidence type.'}
          </Text>
        )}
        {ready && stale && (
          <Text size="sm">Out of date proposals cannot be approved or rejected.</Text>
        )}
        {make.error && <Alert color="red">{make.error.message}</Alert>}
      </Stack>
      <BulkDecisionModal
        preview={preview}
        onClose={() => setPreview(null)}
        onDone={onChanged}
        onRenew={() => {
          if (make.variables) make.mutate(make.variables);
        }}
        renewing={make.isPending}
      />
    </Card>
  );
}
