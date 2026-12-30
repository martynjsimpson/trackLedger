import { FileControls } from '../components/FileControls';
import { useEffect, useMemo, useState } from 'react';
import { ResetFiltersButton } from '../components/ResetFiltersButton';
import { RecordingRulePanel } from '../components/RecordingRulePanel';
import { waveform, type Envelope } from '../playback/envelope';
import {
  Alert, Badge, Button, Card, Code, Group, Loader, Modal, Pagination, SegmentedControl,
  Select, SimpleGrid, Stack, Table, Text, Title, Tooltip,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, isTerminal, type BulkPreview, type CandidatePair, type DuplicateGroupRow,
  type MechanismCoverage, type PairSide,
} from '../api';
import { readJobHandle, saveJobHandle } from '../jobHandles';
import { GroupDetailDrawer } from '../components/GroupDetailDrawer';
import { QualityShort } from '../components/Quality';
import { SIGNS_DO_NOT_CHOOSE } from '../components/qualityText';
import { PageIntro } from '../components/PageIntro';

/**
 * The duplicate review workspace.
 *
 * The shape follows the question the release answers: *which files may be the
 * same, what says so, and which copies should I keep?* So proven equality and
 * acoustic similarity are separate tabs rather than one list — they are
 * different claims and lead to different actions, and merging them is how a
 * tool ends up inviting somebody to delete an extended mix.
 *
 * Three things the header does on purpose:
 *
 * **It leads with what has not been analysed.** A count of duplicates is
 * meaningless without knowing what it is a count *of*, and the honest answer
 * on a real library is usually "most of it, with these gaps".
 *
 * **It says when a program is missing**, and what is lost — because the release
 * works without FFmpeg and Chromaprint, with fewer mechanisms, and an owner
 * should be told rather than left wondering why nothing matched.
 *
 * **It never shows a single "duplicates" number.** A file byte-identical to one
 * copy and acoustically similar to another is one file in two situations.
 */

/**
 * What a score means, per mechanism.
 *
 * Two different measurements that would otherwise look identical on screen:
 * an acoustic score is about the audio, a text score is about the tags, and a
 * text score of 100% says nothing whatsoever about whether two files hold the
 * same recording.
 */
const SCORE_MEANING: Record<string, string> = {
  fingerprint:
    'The fraction of fingerprint bits that agree over the best alignment found. Evidence about the audio — not a probability, and not calibrated.',
  text: 'How closely the artist, title and filename agree. This says nothing about the audio: a different recording of the same song scores 100% here.',
};

const RELATION_OPTIONS = [
  { value: '', label: 'All proven equality' },
  { value: 'bytes', label: 'Identical files' },
  { value: 'payload', label: 'Identical audio' },
  { value: 'decoded', label: 'Identical when decoded' },
];

const CLASSIFICATION_OPTIONS = [
  { value: '', label: 'All candidates' },
  { value: 'probable_recording', label: 'Probably the same recording' },
  { value: 'related_candidate', label: 'Related' },
  { value: 'text_candidate', label: 'Similar tags' },
];

const DECISION_OPTIONS = [
  { value: '', label: 'Any' },
  { value: 'undecided', label: 'Not yet reviewed' },
  { value: 'decided', label: 'Reviewed' },
];

const RECOMMENDATION_OPTIONS = [
  { value: '', label: 'Any suggestion' },
  { value: 'recommended', label: 'Keeper suggested' },
  { value: 'unresolved', label: 'Held for you to decide' },
  { value: 'no_valid_file', label: 'No valid copy' },
];

/** Where another page wants the duplicates to open. */
export interface DuplicatesTarget {
  tab?: 'groups' | 'candidates';
  /** The verdict filter on candidates. */
  decision?: string;
  /** The review state and suggestion filters on proven equality. */
  decision_status?: string;
  recommendation?: string;
}

export function DuplicatesPage({ initial = {} }: { initial?: DuplicatesTarget }) {
  const client = useQueryClient();
  const [tab, setTab] = useState<'groups' | 'candidates'>(initial.tab ?? 'groups');
  const [relation, setRelation] = useState('');
  const [decisionStatus, setDecisionStatus] = useState(initial.decision_status ?? '');
  const [recommendation, setRecommendation] = useState(initial.recommendation ?? '');
  const [page, setPage] = useState(1);
  const [classification, setClassification] = useState('');
  const [pairDecision, setPairDecision] = useState(initial.decision ?? 'undecided');
  const [pairPage, setPairPage] = useState(1);
  const groupsFiltered = !!(relation || decisionStatus || recommendation);
  // 'Any' ('') is the unfiltered verdict; the page opens on 'Needs review', which is a filter.
  const pairsFiltered = !!(classification || pairDecision);
  const resetGroupFilters = () => {
    setRelation('');
    setDecisionStatus('');
    setRecommendation('');
    setPage(1);
  };
  const resetPairFilters = () => {
    setClassification('');
    setPairDecision('');
    setPairPage(1);
  };
  const [openGroup, setOpenGroup] = useState<string | null>(null);
  const [bulk, setBulk] = useState<(BulkPreview & {batch_id:string}) | null>(null);

  const summary = useQuery({
    queryKey: ['duplicate-summary'],
    queryFn: api.duplicateSummary,
  });
  const status = useQuery({
    queryKey: ['analysis-status'],
    queryFn: api.analysisStatus,
    refetchInterval: (query) => (query.state.data?.current_operation ? 2000 : 30000),
  });

  const running = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    refetchInterval: 4000,
    select: (data) =>
      data.jobs.find((job) => job.kind === 'duplicate_analysis' && !isTerminal(job.state)),
  });

  const refresh = () => {
    for (const key of [
      'duplicate-summary',
      'analysis-status',
      'duplicate-groups',
      'duplicate-pairs',
      'jobs',
      'overview',
    ]) {
      void client.invalidateQueries({ queryKey: [key] });
    }
  };

  const start = useMutation({
    mutationFn: (mode: 'incremental' | 'full') => api.startAnalysis(mode),
    // A refusal usually means a job this page has not seen yet.
    onSettled: refresh,
  });

  const groups = useQuery({
    queryKey: ['duplicate-groups', relation, decisionStatus, recommendation, page],
    queryFn: () =>
      api.duplicateGroups({
        relation: relation || undefined,
        decision_status: decisionStatus || undefined,
        recommendation: recommendation || undefined,
        page,
        page_size: 25,
      }),
    enabled: tab === 'groups',
  });

  const pairs = useQuery({
    queryKey: ['duplicate-pairs', classification, pairDecision, pairPage],
    queryFn: () =>
      api.duplicatePairs({
        classification: classification || undefined,
        decision: pairDecision || undefined,
        page: pairPage,
        page_size: 25,
      }),
    enabled: tab === 'candidates',
  });

  const visibleTracks = new Map<string, PairSide>();
  for (const pair of pairs.data?.pairs ?? []) {
    for (const side of [pair.a, pair.b]) {
      if (side?.playable) visibleTracks.set(side.revision_id, side);
    }
  }
  const revisions = [...visibleTracks.keys()].sort();
  const previews = useQuery({
    queryKey: ['candidate-waveforms', revisions],
    queryFn: () => api.cachedPeaks(revisions),
    enabled: tab === 'candidates' && revisions.length > 0,
    refetchInterval: (query) =>
      tab === 'candidates' && Object.values(query.state.data ?? {}).some((e) => e.status === 'pending')
        ? 2000 : false,
  });

  const missingTracks = [...visibleTracks.values()].filter(
    (side) => previews.data && !previews.data[side.revision_id],
  );
  const generateWaveforms = useMutation({
    mutationFn: async (tracks: PairSide[]) => {
      let failed = 0;
      for (const track of tracks) {
        try {
          const result = await api.peaks(track.file_id, track.revision_id);
          if (result.status === 'unavailable') failed++;
        } catch {
          failed++;
        }
      }
      if (failed) throw new Error(`Could not generate waveforms for ${failed} of ${tracks.length} tracks.`);
    },
    onSettled: () => client.invalidateQueries({ queryKey: ['candidate-waveforms'] }),
  });

  const [batchId, setBatchId] = useState(() => readJobHandle('keeper-batch'));
  const [skipPage, setSkipPage] = useState(1);
  const [showBatch, setShowBatch] = useState(false);
  const batchStatus = useQuery({
    queryKey: ['keeper-batch', batchId, skipPage],
    enabled: !!batchId,
    queryFn: () => api.keeperStatus(batchId ?? '', skipPage),
    refetchInterval: (q) => (q.state.data && isTerminal(q.state.data.state) ? false : 2000),
  });
  useEffect(() => {
    if (batchStatus.data && isTerminal(batchStatus.data.state)) {
      for (const key of ['duplicate-groups', 'duplicate-summary', 'job-activity'])
        void client.invalidateQueries({ queryKey: [key] });
    }
  }, [batchStatus.data, client]);
  const preview = useMutation({
    mutationFn: () => api.keeperPreview(relation),
    onSuccess: setBulk,
  });
  const apply = useMutation({
    mutationFn: api.confirmKeepers,
    onSuccess: (_job, id) => {
      saveJobHandle('keeper-batch', id);
      setBatchId(id);
      setSkipPage(1);
      setShowBatch(true);
      setBulk(null);
      refresh();
    },
  });

  const resumeBatch = useMutation({
    mutationFn: api.retryJob,
    onSuccess: () => batchStatus.refetch(),
  });
  const job = running.data;

  return (
    <Stack gap="lg">
      <Group justify="space-between" align="flex-start">
        <Stack gap={2}>
          <Title order={2}>Duplicates</Title>
          <PageIntro page="duplicates" />
        </Stack>
        <Group gap="xs">
          <Button
            size="sm"
            loading={start.isPending || job !== undefined}
            disabled={job !== undefined}
            onClick={() => start.mutate('incremental')}
          >
            {job ? 'Checking for duplicates…' : 'Check for duplicates'}
          </Button>
          <Tooltip
            multiline
            w={260}
            withArrow
            label="Recomputes every piece of evidence from scratch, ignoring what is stored. Slow, and the answer to not trusting the stored results."
          >
            <Button
              size="sm"
              variant="default"
              loading={start.isPending}
              disabled={job !== undefined}
              onClick={() => start.mutate('full')}
            >
              Check everything again
            </Button>
          </Tooltip>
        </Group>
      </Group>

      {start.error && <Alert color="red">{start.error.message}</Alert>}

      {job && (
        <Alert color="blue" title="Checking for duplicates">
          <Text size="sm">{job.progress.stage ?? 'starting'}</Text>
        </Alert>
      )}

      {(summary.error ?? status.error) && (
        <Alert color="red">{(summary.error ?? status.error)?.message}</Alert>
      )}

      {status.data && <Coverage status={status.data} />}

      {summary.data && <Counts summary={summary.data} />}

      <SegmentedControl
        value={tab}
        onChange={(value) => setTab(value === 'candidates' ? 'candidates' : 'groups')}
        data={[
          {
            value: 'groups',
            label: `Proven equality${summary.data ? ` (${summary.data.groups.total})` : ''}`,
          },
          {
            value: 'candidates',
            label: `Candidates${summary.data ? ` (${summary.data.candidate_pairs.total})` : ''}`,
          },
        ]}
      />

      {tab === 'groups' && (
        <Stack gap="sm">
          <Group gap="sm" align="flex-end">
            <Select
              size="xs"
              label="Evidence"
              data={RELATION_OPTIONS}
              value={relation}
              onChange={(value) => {
                setRelation(value ?? '');
                setPage(1);
              }}
              w={190}
            />
            <Select
              size="xs"
              label="Review state"
              data={DECISION_OPTIONS}
              value={decisionStatus}
              onChange={(value) => {
                setDecisionStatus(value ?? '');
                setPage(1);
              }}
              w={160}
            />
            <Select
              size="xs"
              label="Suggestion"
              data={RECOMMENDATION_OPTIONS}
              value={recommendation}
              onChange={(value) => {
                setRecommendation(value ?? '');
                setPage(1);
              }}
              w={200}
            />
            <ResetFiltersButton size="xs" filtered={groupsFiltered} onReset={resetGroupFilters} />
            <Tooltip
              multiline
              w={280}
              withArrow
              label="Accept the recommended keeper across eligible proven equality groups."
            >
              <Button
                size="xs"
                variant="light"
                loading={preview.isPending}
                onClick={() => preview.mutate()}
              >
                Accept suggested keepers…
              </Button>
            </Tooltip>
          </Group>

          {groups.isPending && <Loader size="sm" />}
          {groups.error && <Alert color="red">{groups.error.message}</Alert>}
          {groups.data && groups.data.total === 0 && (
            <Alert color="gray" title="Nothing proven identical">
              {status.data?.last_analysis
                ? 'No group of files is byte, audio or sample identical. Candidates may still be worth a look.'
                : 'The library has not been checked for duplicates yet, so nothing has been compared.'}
            </Alert>
          )}
          {groups.data && groups.data.total > 0 && (
            <>
              <GroupTable rows={groups.data.groups} onOpen={setOpenGroup} />
              <Group justify="space-between">
                <Text size="xs" c="dimmed">
                  {groups.data.total.toLocaleString()} group(s)
                </Text>
                {groups.data.pages > 1 && (
                  <Pagination
                    size="sm"
                    total={groups.data.pages}
                    value={page}
                    onChange={setPage}
                  />
                )}
              </Group>
            </>
          )}
        </Stack>
      )}

      {tab === 'candidates' && (
        <Stack gap="sm">
          <RecordingRulePanel/>
          <Group gap="sm" align="flex-end">
            <Select
              size="xs"
              label="What the evidence suggests"
              data={CLASSIFICATION_OPTIONS}
              value={classification}
              onChange={(value) => {
                setClassification(value ?? '');
                setPairPage(1);
              }}
              w={250}
            />
            <Select
              size="xs"
              label="Your verdict"
              data={[
                { value: 'undecided', label: 'Needs review' },
                { value: 'automatic', label: 'Automatically matched' },
                { value: 'equivalent', label: 'Confirmed the same' },
                { value: 'distinct', label: 'Judged different' },
                { value: '', label: 'Any' },
              ]}
              value={pairDecision}
              onChange={(value) => {
                setPairDecision(value ?? '');
                setPairPage(1);
              }}
              w={200}
            />
            <ResetFiltersButton filtered={pairsFiltered} onReset={resetPairFilters} />
            <Button
              variant="light"
              loading={generateWaveforms.isPending}
              disabled={previews.isError || missingTracks.length === 0}
              onClick={() => generateWaveforms.mutate(missingTracks)}
            >
              Generate waveforms
            </Button>
          </Group>

          {generateWaveforms.error && <Alert color="red">{generateWaveforms.error.message}</Alert>}
          {pairs.isPending && <Loader size="sm" />}
          {pairs.error && <Alert color="red">{pairs.error.message}</Alert>}
          {pairs.data && pairs.data.total === 0 && (
            <Alert color="gray" title="No candidates here">
              Nothing matches this filter.
            </Alert>
          )}
          {pairs.data?.pairs.some((pair) => pair.a?.quality || pair.b?.quality) && (
            <Text size="xs" c="dimmed">
              {SIGNS_DO_NOT_CHOOSE}
            </Text>
          )}
          {pairs.data?.pairs.map((pair) => (
            <PairCard key={pair.id} pair={pair} previews={previews.data} previewError={previews.isError} onReviewed={refresh} onOpenGroup={setOpenGroup} />
          ))}
          {pairs.data && pairs.data.pages > 1 && (
            <Pagination
              size="sm"
              total={pairs.data.pages}
              value={pairPage}
              onChange={setPairPage}
            />
          )}
        </Stack>
      )}

      {preview.error && <Alert color="red">{preview.error.message}</Alert>}
      {batchId && <Button variant="subtle" onClick={()=>setShowBatch(true)}>Keeper batch · {batchStatus.data?.state ?? 'Loading'} · {batchStatus.data?.saved ?? 0} saved</Button>}
      <Modal opened={showBatch} onClose={()=>setShowBatch(false)} title="Keeper batch progress">
        {batchStatus.error && <Alert color="red">{batchStatus.error.message}</Alert>}
        {batchStatus.data && <Stack>
          <Text>{batchStatus.data.state} · {batchStatus.data.processed} of {batchStatus.data.total} processed · {batchStatus.data.saved} saved · {batchStatus.data.processed-batchStatus.data.saved} skipped</Text>
          {batchStatus.data.error && <Alert color="red">{batchStatus.data.error}</Alert>}
          {batchStatus.data.skips.map(s=><Text key={s.group_key} size="xs" style={{overflowWrap:'anywhere'}}>{s.group_key}: {s.reason}</Text>)}
          {batchStatus.data.processed-batchStatus.data.saved>50 && <Pagination value={skipPage} onChange={setSkipPage} total={Math.ceil((batchStatus.data.processed-batchStatus.data.saved)/50)}/>}
          {['failed','cancelled'].includes(batchStatus.data.state) && <Button loading={resumeBatch.isPending} onClick={()=>{if(batchStatus.data.job_id) resumeBatch.mutate(batchStatus.data.job_id);}}>Resume unfinished groups</Button>}
          {resumeBatch.error && <Alert color="red">{resumeBatch.error.message}</Alert>}
        </Stack>}
      </Modal>
      <GroupDetailDrawer groupKey={openGroup} onClose={() => setOpenGroup(null)} />

      <Modal
        opened={bulk !== null}
        onClose={() => setBulk(null)}
        title="Accept the suggested keeper in these groups"
        size="lg"
      >
        {apply.error && <Alert color="red">{apply.error.message}</Alert>}{bulk && <BulkPreviewBody preview={bulk} applying={apply.isPending} onApply={()=>apply.mutate(bulk.batch_id)} />}
      </Modal>
    </Stack>
  );
}

/**
 * Coverage first, counts second.
 *
 * "This is a partial picture and here is what is missing" is more useful than a
 * confident number, and it is the difference between a tool an owner trusts and
 * one they check by hand.
 */
function Coverage({ status }: { status: NonNullable<Awaited<ReturnType<typeof api.analysisStatus>>> }) {
  const missing = status.mechanisms.filter((mechanism) => !mechanism.available);
  const lastRun = status.last_analysis;

  return (
    <Stack gap="xs">
      {missing.map((mechanism) => (
        <Alert key={mechanism.mechanism} color="yellow" title={`${mechanism.label} is unavailable`}>
          {mechanism.unavailable_reason}
        </Alert>
      ))}

      {lastRun && !lastRun.coverage_complete && (
        <Alert color="yellow" title="The last check for duplicates did not cover everything">
          <Stack gap={2}>
            <Text size="sm">
              Treat the counts below as a partial picture.
              {lastRun.evidence_failed > 0 &&
                ` ${lastRun.evidence_failed.toLocaleString()} file(s) could not be checked.`}
              {lastRun.evidence_unavailable > 0 &&
                ` ${lastRun.evidence_unavailable.toLocaleString()} evidence checks were unavailable.`}
              {lastRun.blocks_capped > 0 &&
                ` ${lastRun.blocks_capped.toLocaleString()} oversized candidate block(s) were skipped.`}
              {lastRun.pairs_capped && ' The pair limit for one run was reached.'}
            </Text>
          </Stack>
        </Alert>
      )}

      {status.analysis_is_stale && (
        <Alert color="blue" title="The library has been scanned since it was checked for duplicates">
          Files may have been added or changed. Check for duplicates again to bring the results up to
          date — it only looks at what is new.
        </Alert>
      )}

      <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="sm">
        {status.mechanisms.map((mechanism) => (
          <MechanismCard key={mechanism.mechanism} mechanism={mechanism} />
        ))}
      </SimpleGrid>
    </Stack>
  );
}

function MechanismCard({ mechanism }: { mechanism: MechanismCoverage }) {
  const share =
    mechanism.eligible_files > 0
      ? Math.round((mechanism.with_evidence / mechanism.eligible_files) * 100)
      : 0;
  return (
    <Tooltip multiline w={300} withArrow label={mechanism.establishes}>
      <Card withBorder radius="md" padding="sm">
        <Stack gap={4}>
          <Text size="xs" c="dimmed" tt="uppercase" fw={600}>
            {mechanism.label}
          </Text>
          {mechanism.available ? (
            <>
              <Text fz={24} fw={700} lh={1}>
                {share}%
              </Text>
              <Text fz="xs" c="dimmed">
                {mechanism.with_evidence.toLocaleString()} of{' '}
                {mechanism.eligible_files.toLocaleString()} files
              </Text>
              {/* Each of these means something different, and collapsing them
                  into "no evidence" would make the figure unreadable. */}
              <Stack gap={0}>
                {mechanism.not_yet_analysed > 0 && (
                  <Text fz={10} c="dimmed">
                    {mechanism.not_yet_analysed.toLocaleString()} not checked yet
                  </Text>
                )}
                {mechanism.not_applicable > 0 && (
                  <Text fz={10} c="dimmed">
                    {mechanism.not_applicable.toLocaleString()} not applicable
                  </Text>
                )}
                {mechanism.failed > 0 && (
                  <Text fz={10} c="red.4">
                    {mechanism.failed.toLocaleString()} failed
                  </Text>
                )}
              </Stack>
            </>
          ) : (
            <Text fz="sm" c="yellow.4">
              Needs {mechanism.needs}
            </Text>
          )}
        </Stack>
      </Card>
    </Tooltip>
  );
}

/** Counts, kept apart. There is deliberately no single total. */
function Counts({ summary }: { summary: NonNullable<Awaited<ReturnType<typeof api.duplicateSummary>>> }) {
  const tiles: { label: string; value: number; hint: string }[] = [
    {
      label: 'Groups awaiting review',
      value: summary.groups.awaiting_review,
      hint: 'Sets of files proven identical that you have not decided about yet.',
    },
    {
      label: 'Redundant copies',
      value: summary.files.redundant_copies_in_equality_groups,
      hint: 'Members minus one per proven group. The honest reading of how much is duplicated — not a storage saving, which this release does not project.',
    },
    {
      label: 'Candidates to judge',
      value: summary.candidate_pairs.total,
      hint: 'Pairs where the evidence suggests a relationship but does not establish one. Never decided automatically.',
    },
    {
      label: 'Copies you marked unwanted',
      value: summary.decisions.dispositions.unwanted ?? 0,
      hint: 'Recorded intent. Nothing has been moved or deleted — no release ever permanently deletes music.',
    },
  ];

  return (
    <SimpleGrid cols={{ base: 1, sm: 2, lg: 4 }} spacing="sm">
      {tiles.map((tile) => (
        <Tooltip key={tile.label} multiline w={280} withArrow label={tile.hint}>
          <Card withBorder radius="md" padding="md">
            <Stack gap={4}>
              <Text size="xs" c="dimmed" tt="uppercase" fw={600} lh={1.2}>
                {tile.label}
              </Text>
              <Text fz={32} fw={700} lh={1}>
                {tile.value.toLocaleString()}
              </Text>
            </Stack>
          </Card>
        </Tooltip>
      ))}
    </SimpleGrid>
  );
}

const keeperReasons: Record<string, string> = {
  preferred_location: 'Equal on audio, metadata and artwork, so location decides:',
  best_audio_quality: 'Best audio quality',
  metadata_completeness: 'Equal audio quality, so the more completely tagged copy wins.',
  artwork_quality: 'Equal audio and metadata, so the better embedded artwork wins.',
  deterministic_tie_break: 'The copies tie on every criterion. Either is a good keeper.',
  only_valid_audio: 'Only valid audio',
  only_candidate: 'Only candidate',
};

function GroupTable({
  rows,
  onOpen,
}: {
  rows: DuplicateGroupRow[];
  onOpen: (key: string) => void;
}) {
  return (
    <Table.ScrollContainer minWidth={900}>
      <Table layout="fixed" striped highlightOnHover withTableBorder fz="sm">
        <Table.Thead>
          <Table.Tr>
            <Table.Th w={152}>Evidence</Table.Th>
            <Table.Th w={64}>Copies</Table.Th>
            <Table.Th w="25%">Why this copy?</Table.Th>
            <Table.Th>Recommended keeper</Table.Th>
            <Table.Th w={128}>State</Table.Th>
            <Table.Th w={80} aria-label="Actions" />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((row) => (
            <Table.Tr key={row.group_key}>
              <Table.Td>
                <Tooltip multiline w={280} withArrow label={row.meaning.caution ?? ''}>
                  <Text size="sm" fw={500} style={{ cursor: 'help' }}>
                    {row.meaning.label ?? row.relation}
                  </Text>
                </Tooltip>
              </Table.Td>
              <Table.Td>{row.member_count}</Table.Td>
              <Table.Td>
                <Text size="sm">
                  {row.recommendation
                    ? keeperReasons[row.recommendation.reason_code] ?? row.recommendation.summary
                    : '—'}
                </Text>
              </Table.Td>
              <Table.Td>
                {row.recommendation?.outcome === 'recommended' ? (
                  <Stack gap={2}>
                    <Text size="sm" fw={600} style={{ overflowWrap: 'anywhere' }}>
                      {row.recommendation.path?.split('/').pop() || 'Suggested copy'}
                    </Text>
                    {row.recommendation.path?.includes('/') && (
                      <Text size="xs" style={{ overflowWrap: 'anywhere' }}>
                        {row.recommendation.path.slice(0, row.recommendation.path.lastIndexOf('/'))}/
                      </Text>
                    )}
                  </Stack>
                ) : (
                  <Text size="sm" c={row.recommendation ? 'yellow.4' : 'dimmed'}>
                    {row.recommendation?.outcome === 'unresolved'
                      ? 'Held for you to decide'
                      : row.recommendation ? 'No valid copy' : 'Not computed'}
                  </Text>
                )}
              </Table.Td>
              <Table.Td>
                <Group gap={4}>
                  {row.settled_by ? (
                    <Badge size="xs" color="teal">
                      settled by wider group
                    </Badge>
                  ) : row.needs_review ? (
                    <Badge size="xs" color="gray">
                      not reviewed
                    </Badge>
                  ) : (
                    <Badge size="xs" color="green">
                      {row.decided_members} decided
                    </Badge>
                  )}
                  {row.stale_decisions > 0 && (
                    <Badge size="xs" color="yellow">
                      {row.stale_decisions} changed
                    </Badge>
                  )}
                </Group>
              </Table.Td>
              <Table.Td>
                <Button size="compact-xs" variant="subtle" onClick={() => onOpen(row.group_key)}>
                  Review
                </Button>
              </Table.Td>
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}

/**
 * One candidate pair, with its evidence spelled out.
 *
 * The score is shown with its coverage, alignment and duration difference,
 * and labelled as evidence rather than confidence — because it is the fraction
 * of fingerprint bits that agree, not a probability, and presenting "93%" on
 * its own invites it to be read as the latter.
 */
function PairCard({
  pair,
  previews,
  previewError,
  onReviewed,
  onOpenGroup,
}: {
  pair: CandidatePair;
  previews: Record<string, Envelope> | undefined;
  previewError: boolean;
  onReviewed: () => void;
  onOpenGroup: (key: string) => void;
}) {
  const decide = useMutation({
    mutationFn: (verdict: 'distinct' | 'equivalent') => api.decidePair(pair.id, verdict),
    onSuccess: onReviewed,
  });

  function duration(side: PairSide | null) {
    const envelope = side && previews?.[side.revision_id];
    return envelope?.status === 'ready' && envelope.duration_ms
      ? envelope.duration_ms / 1000 : side?.duration_seconds ?? 0;
  }
  const longest = Math.max(duration(pair.a), duration(pair.b));
  const evidence = pair.evidence as {
    coverage?: number;
    offset_seconds?: number;
    duration_delta_seconds?: number | null;
    duration_corroborates?: boolean;
    contradictions?: string[];
    verdict?: string;
  };

  return (
    <Card withBorder radius="md" padding="sm">
      <Stack gap="xs">
        {/* Both groups may wrap: held on one line, the buttons are clipped by
            the card on a narrow screen. */}
        <Group justify="space-between">
          <Group gap="xs">
            <Tooltip multiline w={300} withArrow label={pair.meaning.caution ?? ''}>
              <Badge
                variant="light"
                color={pair.classification === 'probable_recording' ? 'indigo' : 'gray'}
                style={{ cursor: 'help' }}
              >
                {pair.meaning.label ?? pair.classification}
              </Badge>
            </Tooltip>
            {pair.score !== null && (
              // The label follows the method. A text score and an acoustic
              // score are different measurements of different things, and
              // describing one with the other's explanation — which an
              // earlier version did — is exactly the conflation the evidence
              // model exists to prevent.
              <Tooltip multiline w={300} withArrow label={SCORE_MEANING[pair.method] ?? ''}>
                <Text fz="xs" c="dimmed" style={{ cursor: 'help' }}>
                  {pair.method === 'text' ? 'tags match' : 'audio similarity'}{' '}
                  {(pair.score * 100).toFixed(1)}%
                </Text>
              </Tooltip>
            )}
            {pair.decision && (
              <Badge size="xs" color={pair.decision.verdict === 'distinct' ? 'gray' : 'green'}>
                {pair.decision.automatic ? 'Automatically matched' : `you judged: ${pair.decision.verdict}`}
              </Badge>
            )}
          </Group>
          <Group gap={4}>
            {pair.decision?.verdict === 'equivalent' && (
              <Button
                size="compact-xs"
                variant="light"
                onClick={() => onOpenGroup(pair.review_group_key)}
              >
                Choose a keeper
              </Button>
            )}
            <Button
              size="compact-xs"
              variant="light"
              loading={decide.isPending}
              onClick={() => decide.mutate('equivalent')}
            >
              Same recording
            </Button>
            <Button
              size="compact-xs"
              variant="subtle"
              color="gray"
              loading={decide.isPending}
              onClick={() => decide.mutate('distinct')}
            >
              Different
            </Button>
          </Group>
        </Group>

        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="xs">
          {[pair.a, pair.b].map((side, index) =>
            side ? (
              <Card key={side.revision_id} withBorder radius="sm" padding="xs" bg="dark.7">
                <Stack gap={2}>
                  <CandidateWaveform
                    side={side}
                    envelope={previews?.[side.revision_id]}
                    seconds={duration(side)}
                    longest={longest}
                    loading={!previews && !previewError}
                    error={previewError}
                  />
                  <Text fz="xs" style={{ wordBreak: 'break-all' }}>
                    {side.path}
                  </Text>
                  <FileControls file={side} />
                  {side.playable && pair.verification?.weakest_at !== undefined && !pair.decision && <details>
                    <summary>Audition difference</summary><audio controls preload="none" src={api.audioUrl(side.file_id,side.revision_id)+ '#t='+Math.max(0,(index===1 ? pair.verification.weakest_b_at ?? pair.verification.weakest_at : pair.verification.weakest_at)-2)}/>
                  </details>}
                  <Text fz="xs" c="dimmed">
                    {side.artist ?? '—'} — {side.title ?? '—'}
                  </Text>
                  <Text fz={10} c="dimmed">
                    {side.container ?? '?'} / {side.audio_codec ?? '?'}
                    {side.lossless ? ' · lossless' : ''}
                    {side.bitrate_bps ? ` · ${Math.round(side.bitrate_bps / 1000)} kbps` : ''}
                    {side.duration_seconds
                      ? ` · ${Math.floor(side.duration_seconds / 60)}:${String(
                          Math.round(side.duration_seconds % 60),
                        ).padStart(2, '0')}`
                      : ''}
                  </Text>
                  {side.quality && <QualityShort quality={side.quality} />}
                </Stack>
              </Card>
            ) : (
              <Card key={index} withBorder radius="sm" padding="xs">
                <Text fz="xs" c="dimmed">
                  this file is no longer in the catalogue
                </Text>
              </Card>
            ),
          )}
        </SimpleGrid>

        <Group gap="md" wrap="wrap">
          {evidence.coverage !== undefined && (
            <Tooltip
              multiline
              w={300}
              withArrow
              label="How much of the longer recording the matching region covers. Measured against the longer one deliberately: a short edit matches the opening of a long mix perfectly, and dividing by the shorter would call that a full-track match."
            >
              <Text fz="xs" c="dimmed" style={{ cursor: 'help' }}>
                covers {(evidence.coverage * 100).toFixed(0)}% of the longer
              </Text>
            </Tooltip>
          )}
          {evidence.offset_seconds !== undefined && evidence.offset_seconds !== 0 && (
            <Text fz="xs" c="dimmed">
              aligned {Math.abs(evidence.offset_seconds).toFixed(1)}s apart
            </Text>
          )}
          {evidence.duration_delta_seconds !== undefined &&
            evidence.duration_delta_seconds !== null && (
              <Text fz="xs" c={evidence.duration_corroborates === false ? 'yellow.4' : 'dimmed'}>
                {evidence.duration_delta_seconds === 0 ? 'Durations match to recorded precision' : `Duration difference ${evidence.duration_delta_seconds.toFixed(2)} s`}
              </Text>
            )}
          {(evidence.contradictions ?? []).length > 0 && (
            <Text fz="xs" c="yellow.4">
              version markers disagree: {(evidence.contradictions ?? []).join(', ')}
            </Text>
          )}
        </Group>

        {pair.decision?.automatic && <Text size="xs">{pair.decision.rationale}</Text>}
        {pair.verification && <Text size="xs">{pair.verification.explanation}
          {pair.verification.leading !== undefined && ` · Leading silence difference ${pair.verification.leading.toFixed(2)} s · Trailing silence difference ${pair.verification.trailing?.toFixed(2)} s · Musical duration difference ${pair.verification.duration?.toFixed(2)} s`}</Text>}
        {evidence.verdict && (
          <Text fz={10} c="dimmed">
            {evidence.verdict}
          </Text>
        )}
      </Stack>
    </Card>
  );
}

function CandidateWaveform({ side, envelope, seconds, longest, loading, error }: {
  side: PairSide;
  envelope?: Envelope;
  seconds: number;
  longest: number;
  loading: boolean;
  error: boolean;
}) {
  const shape = useMemo(() => waveform(envelope, side.file_id), [envelope, side.file_id]);
  return (
    <div style={{ height: 48, background: 'var(--mantine-color-default-hover)', display: 'flex', alignItems: 'center' }}>
      {shape && seconds > 0 && longest > 0 ? (
        <svg role="img" aria-label={`Waveform for ${side.path}`}
          width={`${100 * seconds / longest}%`} height="40"
          viewBox={`0 0 ${shape.count} 2`} preserveAspectRatio="none">
          <path d={shape.path} fill="var(--mantine-color-indigo-4)" />
        </svg>
      ) : (
        <Text size="xs" px="xs" c="dimmed">
          {!side.playable || error ? 'Waveform unavailable'
            : loading ? 'Loading waveform…'
            : envelope?.status === 'pending' ? 'Generating waveform…'
            : envelope ? 'Waveform unavailable' : 'Play to generate waveform'}
        </Text>
      )}
    </div>
  );
}

/**
 * The bulk preview.
 *
 * Shown before anything changes, with every exception and its reason — because
 * a bulk action over hundreds of groups will always contain some that cannot be
 * settled, and reporting those afterwards is too late.
 */
function BulkPreviewBody({
  preview,
  applying,
  onApply,
}: {
  preview: BulkPreview;
  applying: boolean;
  onApply: () => void;
}) {
  const count = preview.groups_to_apply ?? 0;
  const applicable = preview.preview ?? [];


  return (
    <Stack gap="md">
      <Text size="sm">
        {count === 0
          ? 'Nothing in this selection can be accepted in bulk.'
          : `This will mark one copy as the keeper and ${preview.copies_to_mark_unwanted?.toLocaleString() ?? 0} as unwanted, across ${count.toLocaleString()} group(s) covering ${preview.files_affected?.toLocaleString() ?? 0} files.`}
      </Text>
      <Text size="xs" c="dimmed">
        Recorded as what you want. Nothing is moved, changed or deleted by this.
      </Text>

      <Text size="xs">{preview.groups_requested.toLocaleString()} proven groups in scope · {(preview.groups_requested-count).toLocaleString()} already decided, stale or without an eligible keeper.</Text>
      {count > 0 && (
        <Table fz="xs" striped withTableBorder>
          <Table.Thead>
            <Table.Tr>
              <Table.Th>Group</Table.Th>
              <Table.Th>Copies</Table.Th>
              <Table.Th>Why that keeper</Table.Th>
            </Table.Tr>
          </Table.Thead>
          <Table.Tbody>
            {applicable.slice(0, 50).map((entry) => (
              <Table.Tr key={entry.group_key}>
                <Table.Td>
                  <Code fz={10}>{entry.group_key.slice(0, 48)}…</Code>
                </Table.Td>
                <Table.Td>{entry.members}</Table.Td>
                <Table.Td>{entry.reason ?? '—'}</Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      {count > 50 && (
        <Text size="xs" c="dimmed">
          Showing the first 50 of {count.toLocaleString()}.
        </Text>
      )}

      {preview.exceptions.length > 0 && (
        <Alert color="yellow" title={`${preview.exceptions.length} group(s) will be skipped`}>
          <Stack gap={2}>
            {preview.exceptions.slice(0, 8).map((exception) => (
              <Text key={exception.group_key} fz="xs" style={{ overflowWrap: 'anywhere' }}>
                {exception.reason}
              </Text>
            ))}
            {preview.exceptions.length > 8 && (
              <Text fz="xs" c="dimmed">
                …and {preview.exceptions.length - 8} more.
              </Text>
            )}
          </Stack>
        </Alert>
      )}

      <Group justify="flex-end">
        <Button
          loading={applying}
          disabled={count === 0}
          onClick={onApply}
        >
          Accept {count.toLocaleString()} suggestion(s)
        </Button>
      </Group>
    </Stack>
  );
}
