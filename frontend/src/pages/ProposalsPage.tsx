import { useEffect, useState } from 'react';
import {
  Alert, Badge, Button, Card, Checkbox, Group, Loader, NativeSelect, Pagination, Progress,
  Stack, Table, Text, Title, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, isTerminal, type ActionType, type BulkSelection, type BulkVerb, type Confidence,
  type DecisionPreview, type EvidenceClass, type Job, type ProposalFilter, type ProposalGroupBy,
  type ProposalSummary, type Verdict,
} from '../api';
import { BulkDecisionModal } from '../components/BulkDecisionModal';
import { ProposalDrawer } from '../components/ProposalDrawer';
import { ResetFiltersButton } from '../components/ResetFiltersButton';
import { SortableHeader, useTableSort } from '../components/SortableHeader';
import {
  ChangeSummary, CONFIDENCE_CLASSES, CONFIDENCE_LABEL, DecisionBadge, EVIDENCE_LABEL, fieldLabel,
  TYPE_LABEL,
} from '../components/proposalText';

type Status = 'undecided' | 'approved' | 'rejected' | 'stale';

interface Filters {
  status: Status;
  type: ActionType | '';
  evidence: EvidenceClass | '';
  confidence: Confidence | '';
  facet: string;
  conflict: '' | 'true' | 'false';
}

const UNFILTERED: Filters = {
  status: 'undecided',
  type: '',
  evidence: '',
  confidence: '',
  facet: '',
  conflict: '',
};

const STATUS_LABEL: Record<Status, string> = {
  undecided: 'Undecided',
  approved: 'Approved',
  rejected: 'Rejected',
  stale: 'Out of date',
};

const FACETS = [
  'state', 'release', 'artwork', 'artist', 'title', 'genre', 'bpm', 'musical_key', 'comment',
];

const facetLabel = (value: string) =>
  value === 'state' ? 'Whether a copy stays' : fieldLabel(value);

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
  decisions: 'you made or withdrew review decisions',
  policy: 'the rules changed',
  evaluator: 'an upgrade changed how proposals are worked out',
};

const options = (labels: Record<string, string>, all: string) => [
  { value: '', label: all },
  ...Object.entries(labels).map(([value, label]) => ({ value, label })),
];

function toQuery(filters: Filters): ProposalFilter {
  return {
    status: filters.status === 'stale' ? 'stale' : 'proposed',
    decision: filters.status === 'stale' ? undefined : filters.status,
    type: filters.type,
    evidence_class: filters.evidence,
    confidence: filters.confidence,
    facet: filters.facet,
    has_conflict: filters.conflict === '' ? undefined : filters.conflict === 'true',
  };
}

const DATA_KEYS = ['proposals', 'proposal-groups', 'proposal-summary', 'simulation'];

export function ProposalsPage() {
  const client = useQueryClient();
  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: 2000,
    select: (data) => data.jobs.filter((job) => job.kind === 'policy_simulation'),
  });
  const running = jobs.data?.find((job) => !isTerminal(job.state));
  const refresh = () => {
    for (const key of DATA_KEYS) void client.invalidateQueries({ queryKey: [key] });
  };
  // A simulation starting or finishing changes everything on this page.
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
  const busy = start.isPending || running !== undefined;
  const failure = summary.error ?? start.error ?? cancel.error;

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

      {data && simulated && data.inputs_changed.length > 0 && !running && (
        <Alert color="yellow" title="These proposals may be behind">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">
              Since the last simulation,{' '}
              {data.inputs_changed.map((key) => CHANGED_WORDS[key] ?? key).join(', and ')}.
              {(data.inputs_changed.includes('evaluator') ||
                data.inputs_changed.includes('policy')) &&
                ' Existing proposals cannot be approved until you simulate again.'}
            </Text>
            <Button size="compact-sm" loading={start.isPending} onClick={simulate}>
              Simulate now
            </Button>
          </Stack>
        </Alert>
      )}

      {data && simulated && <Review summary={data} onSimulate={simulate} onChanged={refresh} />}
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

function RunSummary({
  summary,
  onShowConflicts,
}: {
  summary: ProposalSummary;
  onShowConflicts: () => void;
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
        <Text size="sm" c="dimmed">
          No moves or renames are proposed yet: every file stays where it is.
        </Text>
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
  onSimulate,
  onChanged,
}: {
  summary: ProposalSummary;
  onSimulate: () => void;
  onChanged: () => void;
}) {
  const [filters, setFilters] = useState(UNFILTERED);
  const [groupBy, setGroupBy] = useState<ProposalGroupBy | ''>('');
  const [page, setPage] = useState(1);
  const [open, setOpen] = useState<string | null>(null);
  const sorting = useTableSort({ initial: 'path', onSortChange: () => setPage(1) });

  const change = (next: Partial<Filters>) => {
    setFilters((current) => ({ ...current, ...next }));
    setPage(1);
  };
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

  return (
    <>
      <RunSummary
        summary={summary}
        onShowConflicts={() => {
          change({ ...UNFILTERED, conflict: 'true' });
          setGroupBy('');
        }}
      />

      <Group gap="sm" align="flex-end">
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
          data={options(TYPE_LABEL, 'All kinds')}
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
                              {row.blocked && row.status === 'proposed' && (
                                <Text size="xs" c="yellow">
                                  {row.blocked_message}
                                </Text>
                              )}
                              {row.undecided_dependency_count > 0 && (
                                <Text size="xs" c="dimmed">
                                  Waits on {row.undecided_dependency_count} undecided
                                </Text>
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
                  {summary.by_status.proposed === 0 && summary.by_status.stale === 0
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
      />
    </>
  );
}

/** Chooses a scope and asks the server for the exact list it covers. */
function Bulk({ filters, onChanged }: { filters: Filters; onChanged: () => void }) {
  const every = Object.keys(EVIDENCE_LABEL) as EvidenceClass[];
  const allowed = every.filter(
    (value) =>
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
