import { useEffect, useRef, useState } from 'react';
import {
  Alert, Button, Card, Checkbox, Group, Loader, NativeSelect, Pagination, Progress, SimpleGrid, Stack, Table,
  Text, TextInput, Title, UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, type AudioSummary, type AudioTrack, type MeasureState, type MeasureWhat, type Reading,
} from '../api';
import { filename } from '../playback/describe';
import type { CatalogueTarget } from '../pages/CataloguePage';
import { useKeyNotation, type KeyNotation } from '../preferences';
import { useKeyWords } from './keyText';
import { isMeasured, MEASURE_STATE_LABEL, tempoWords } from './measuredText';
import { MetricCard } from './MetricCard';
import { aboutTime } from './metadataText';
import { SignCards } from './SignsToCheck';
import { useAudioSummary } from './useAudioSummary';

/** Everything measured from the audio. Each kind of measurement is one section. */
export function Audio({
  onOpen,
  onOpenCatalogue,
  initialState = '',
}: {
  onOpen: (fileId: string) => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
  /** The list another page asked for. */
  initialState?: string;
}) {
  return (
    <Stack gap="xl">
      <TempoAndKey onOpen={onOpen} initialState={initialState} />
      <PoorAudio onOpenCatalogue={onOpenCatalogue} />
    </Stack>
  );
}

const STATES = Object.keys(MEASURE_STATE_LABEL) as MeasureState[];

/** The job's stage while it stands aside for other work. */
const GAVE_WAY = 'Waiting for other work';

/** The most tracks one comparison with the tags measures. */
const COMPARE_LIMIT = 500;

const NOTATION: [KeyNotation, string][] = [
  ['camelot', 'Camelot'],
  ['open_key', 'Open Key'],
  ['none', 'Nothing'],
];

const tracks = (count: number) => `${count.toLocaleString()} ${count === 1 ? 'track' : 'tracks'}`;

function TempoAndKey({
  onOpen,
  initialState,
}: {
  onOpen: (fileId: string) => void;
  initialState: string;
}) {
  const client = useQueryClient();
  const summary = useAudioSummary();
  const data = summary.data;

  // The list and an open track follow the counts and the job's progress.
  const changed =
    data && JSON.stringify([data.counts, data.quality, data.job?.job_id, data.job?.current]);
  const seen = useRef(changed);
  useEffect(() => {
    if (seen.current !== undefined && seen.current !== changed) {
      void client.invalidateQueries({ queryKey: ['audio-tracks'] });
      void client.invalidateQueries({ queryKey: ['metadata-file'] });
      // Where the signs of poor audio are shown.
      void client.invalidateQueries({ queryKey: ['files'] });
      void client.invalidateQueries({ queryKey: ['file'] });
      void client.invalidateQueries({ queryKey: ['duplicate-group'] });
      void client.invalidateQueries({ queryKey: ['duplicate-pairs'] });
    }
    seen.current = changed;
  }, [changed, client]);

  const start = useMutation({
    mutationFn: api.measureAudio,
    // A refusal means the page was behind, so both outcomes reload it.
    onSettled: () => client.invalidateQueries({ queryKey: ['audio-summary'] }),
  });
  const [notation, setNotation] = useKeyNotation();
  // A card pressed again starts its list afresh, so the list holds what the card counts.
  const [picked, setPicked] = useState<{ state: MeasureState | ''; times: number }>(() => {
    const asked = STATES.find((key) => key === initialState);
    return { state: asked ?? '', times: asked ? 1 : 0 };
  });
  const pick = (state: MeasureState | '') => setPicked((now) => ({ state, times: now.times + 1 }));

  return (
    <Stack gap="md" component="section" aria-label="Tempo and key">
      <Title order={3}>Tempo and key</Title>
      <Text size="sm">
        TrackLedger can work out the tempo and key of tracks that have none, by measuring the sound.
        This happens on your NAS. Nothing is sent anywhere and no file is changed.
      </Text>
      {summary.error && (
        <Alert color="red" title="Could not load tempo and key">
          {summary.error.message}
        </Alert>
      )}
      {summary.isPending && <Loader />}
      {start.error && <Alert color="red">{start.error.message}</Alert>}
      {data && (
        <>
          {(['tempo', 'key'] as const).map((name) => {
            const program = data.programs[name];
            return (
              !program.available && (
                <Alert key={name} color="yellow">
                  {program.detail}
                </Alert>
              )
            );
          })}
          <Measuring
            data={data}
            starting={start.isPending}
            onStart={(retry) => start.mutate({ what: 'missing', retry_failed: retry })}
          />
          <Text size="sm">New values become proposals when you next simulate.</Text>
          <SimpleGrid cols={{ base: 2, sm: 3, lg: 6 }} spacing="md">
            {STATES.map((key) => (
              <MetricCard
                key={key}
                metric={{
                  key,
                  label: MEASURE_STATE_LABEL[key],
                  state: 'ok',
                  count: data.counts[key],
                  detail: null,
                  filter: key,
                }}
                onOpen={() => pick(key)}
              />
            ))}
          </SimpleGrid>
          <Text size="xs" c="dimmed">
            A track can be under two of these, one for tempo and one for key.
          </Text>
          <NativeSelect
            label="Show beside the key"
            value={notation}
            onChange={(event) => {
              const chosen = NOTATION.find(([value]) => value === event.currentTarget.value);
              if (chosen) setNotation(chosen[0]);
            }}
            data={NOTATION.map(([value, label]) => ({ value, label }))}
            maw={240}
          />
          <Tracks
            key={`${picked.state} ${picked.times}`}
            state={picked.state}
            reveal={picked.times > 0}
            onAll={() => pick('')}
            onOpen={onOpen}
          />
          <Compare
            data={data}
            busy={start.isPending}
            onCompare={(what) => start.mutate({ what, retry_failed: false })}
          />
        </>
      )}
    </Stack>
  );
}

function Measuring({
  data,
  starting,
  onStart,
}: {
  data: AudioSummary;
  starting: boolean;
  onStart: (retryFailed: boolean) => void;
}) {
  const { job, to_measure: waiting, seconds, counts } = data;
  if (job) return <Running job={job} />;
  const decoder = data.programs.tempo.available;
  if (waiting === 0 && counts.failed === 0) return null;
  return (
    <Stack gap="xs" align="flex-start">
      {waiting > 0 && (
        <>
          <Text size="sm">
            {waiting === 1
              ? '1 track has no BPM or no key and has not been measured.'
              : `${waiting.toLocaleString()} tracks have no BPM or no key and have not been measured.`}
          </Text>
          <Text size="sm">
            {seconds === null
              ? 'Expect several seconds for each track. A better estimate appears once 20 have been measured.'
              : `This should take ${aboutTime(seconds)}.`}
          </Text>
        </>
      )}
      <Text size="sm">You can stop at any time and carry on later. Scans and other work go first.</Text>
      <Group gap="xs">
        {waiting > 0 && (
          <Button disabled={!decoder || starting} onClick={() => onStart(false)}>
            Measure {tracks(waiting)}
          </Button>
        )}
        {counts.failed > 0 && (
          <Button variant="default" disabled={!decoder || starting} onClick={() => onStart(true)}>
            Try {counts.failed.toLocaleString()} failed{' '}
            {counts.failed === 1 ? 'track' : 'tracks'} again
          </Button>
        )}
      </Group>
    </Stack>
  );
}

function Running({ job }: { job: NonNullable<AudioSummary['job']> }) {
  const client = useQueryClient();
  const stop = useMutation({
    mutationFn: () => api.cancelJob(job.job_id),
    onSettled: () => client.invalidateQueries({ queryKey: ['audio-summary'] }),
  });
  const { current, total } = job;
  const doing = job.what === 'quality' ? 'Checking' : 'Measuring';
  const stopping = job.state === 'cancel_requested';
  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="xs">
        <Group justify="space-between" gap="xs">
          <Stack gap={0}>
            {total !== null && total > 0 && (
              <Text size="sm">
                {doing}: {(current ?? 0).toLocaleString()} of {total.toLocaleString()}
              </Text>
            )}
            {job.stage === GAVE_WAY ? (
              <Text size="sm">Waiting for other work to finish.</Text>
            ) : (
              job.state === 'queued' && <Text size="sm">Waiting to start.</Text>
            )}
          </Stack>
          <Button
            variant="light"
            size="xs"
            loading={stop.isPending}
            disabled={stopping}
            onClick={() => stop.mutate()}
          >
            {stopping ? 'Stopping' : 'Stop'}
          </Button>
        </Group>
        <Progress
          aria-label={`${doing} progress`}
          value={total ? Math.min(100, (100 * (current ?? 0)) / total) : 100}
          animated={!total}
        />
        {stop.error && <Alert color="red">{stop.error.message}</Alert>}
      </Stack>
    </Card>
  );
}

function Tracks({
  state,
  reveal,
  onAll,
  onOpen,
}: {
  state: MeasureState | '';
  /** A card was pressed, so the list is brought into view. */
  reveal: boolean;
  onAll: () => void;
  onOpen: (fileId: string) => void;
}) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const filter = { state, search, page, page_size: 50 };
  const { data, error, isPending } = useQuery({
    queryKey: ['audio-tracks', filter],
    queryFn: () => api.audioTracks(filter),
    placeholderData: (previous) => previous,
  });
  const keyWords = useKeyWords();
  if (data && page > Math.max(1, data.pages)) setPage(Math.max(1, data.pages));
  // The cards fill a phone's screen.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    // Braces: Chrome returns a promise here, and React would call it when closing.
    if (reveal) heading.current?.scrollIntoView?.({ block: 'start' });
  }, [reveal]);

  return (
    <Stack gap="sm">
      <Group gap="xs">
        <Title ref={heading} order={4} style={{ scrollMarginTop: 72 }}>
          {state ? MEASURE_STATE_LABEL[state] : 'Tracks with no BPM or key'}
        </Title>
        {state && (
          <Button size="compact-xs" variant="default" onClick={onAll}>
            All tracks
          </Button>
        )}
      </Group>
      <TextInput
        label="Search"
        placeholder="artist, title, album or path"
        value={search}
        onChange={(event) => {
          setSearch(event.currentTarget.value);
          setPage(1);
        }}
        maw={320}
      />
      {error && (
        <Alert color="red" title="Could not load the tracks">
          {error.message}
        </Alert>
      )}
      {isPending && <Loader />}
      {data && (
        <>
          <Text size="sm" c="dimmed">
            {tracks(data.total)}
          </Text>
          <Card withBorder radius="md" padding={0}>
            <Table.ScrollContainer minWidth={520}>
              <Table highlightOnHover stickyHeader style={{ overflowWrap: 'anywhere' }}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Artist</Table.Th>
                    <Table.Th>Title</Table.Th>
                    <Table.Th>BPM</Table.Th>
                    <Table.Th>Key</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {data.files.map((file) => (
                    <Table.Tr
                      key={file.file_id}
                      style={{ cursor: 'pointer' }}
                      onClick={() => onOpen(file.file_id)}
                    >
                      <Table.Td>{file.artist ?? '—'}</Table.Td>
                      <Table.Td>
                        {/* A button so the track can be opened from the keyboard. */}
                        <UnstyledButton fz="sm">{title(file)}</UnstyledButton>
                      </Table.Td>
                      <Table.Td>{cell(file.tempo, file.bpm, tempoWords)}</Table.Td>
                      <Table.Td>{cell(file.key, file.musical_key, keyWords)}</Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            </Table.ScrollContainer>
            {data.files.length === 0 && (
              <Text p="lg" c="dimmed" ta="center" size="sm">
                No tracks here.
              </Text>
            )}
          </Card>
          {data.pages > 1 && (
            <Group justify="center">
              <Pagination
                value={page}
                onChange={setPage}
                total={data.pages}
                siblings={1}
                getControlProps={(control) => ({ 'aria-label': control })}
              />
            </Group>
          )}
        </>
      )}
    </Stack>
  );
}

const files = (count: number) => `${count.toLocaleString()} ${count === 1 ? 'file' : 'files'}`;

/** The second kind of measuring. One job does both, so a running one shows here too. */
function PoorAudio({
  onOpenCatalogue,
}: {
  onOpenCatalogue?: (target: CatalogueTarget) => void;
}) {
  const client = useQueryClient();
  const { data } = useAudioSummary();
  const start = useMutation({
    mutationFn: api.measureAudio,
    onSettled: () => client.invalidateQueries({ queryKey: ['audio-summary'] }),
  });
  const [together, setTogether] = useState(true);

  // A failure to load is reported once, by the section above.
  if (!data) return null;
  const { quality, job } = data;
  const waiting = quality.to_check;
  // Clipping is checked on every file, so its failures are the files that failed.
  const failed = quality.clipping.failed;
  const { sign, none, unknown } = quality.clipping;
  const tried = sign + none + unknown + failed > 0;
  const bothWaiting = waiting > 0 && data.to_measure > 0 && data.programs.tempo.available;
  const both = bothWaiting && together;
  // One decode serves both, so the longer of the two is the guide, not their sum.
  const seconds =
    both && quality.seconds !== null && data.seconds !== null
      ? Math.max(quality.seconds, data.seconds)
      : quality.seconds;

  return (
    <Stack gap="md" component="section" aria-label="Signs of poor audio">
      <Title order={3}>Signs of poor audio</Title>
      <Text size="sm">
        TrackLedger can look for sound that has been cut off, and show where the high sound stops
        in lossless files. These are signs to check, not facts. They never change which copy is
        suggested.
      </Text>
      {!quality.available && <Alert color="yellow">{quality.detail}</Alert>}
      {start.error && <Alert color="red">{start.error.message}</Alert>}
      {job ? (
        <Running job={job} />
      ) : (
        (waiting > 0 || failed > 0) && (
          <Stack gap="xs" align="flex-start">
            {waiting > 0 && (
              <>
                <Text size="sm">
                  {waiting === 1
                    ? '1 file has not been checked.'
                    : `${waiting.toLocaleString()} files have not been checked.`}
                </Text>
                <Text size="sm">
                  {seconds === null
                    ? 'Expect a few seconds for each file. A better estimate appears once 20 have been checked.'
                    : `This should take ${aboutTime(seconds)}.`}
                </Text>
              </>
            )}
            {bothWaiting && (
              <Checkbox
                checked={together}
                onChange={(event) => setTogether(event.currentTarget.checked)}
                label={`Also work out the tempo and key of ${tracks(data.to_measure)}. Doing both together is quicker.`}
              />
            )}
            <Text size="sm">
              You can stop at any time and carry on later. Scans and other work go first.
            </Text>
            <Group gap="xs">
              {waiting > 0 && (
                <Button
                  disabled={!quality.available || start.isPending}
                  onClick={() =>
                    start.mutate({ what: both ? 'all' : 'quality', retry_failed: false })
                  }
                >
                  Check {files(waiting)}
                </Button>
              )}
              {failed > 0 && (
                <Button
                  variant="default"
                  disabled={!quality.available || start.isPending}
                  onClick={() => start.mutate({ what: 'quality', retry_failed: true })}
                >
                  Try {failed.toLocaleString()} failed {failed === 1 ? 'file' : 'files'} again
                </Button>
              )}
            </Group>
          </Stack>
        )
      )}
      {tried && (
        <SignCards
          quality={quality}
          onOpen={(chosen) => onOpenCatalogue?.({ quality: chosen })}
        />
      )}
    </Stack>
  );
}

const title = (file: AudioTrack) => file.title ?? filename(file.relative_path);

/** One field of a row: the reading, or the tag where the field was not to be measured. */
function cell(reading: Reading | null, tag: string | null, words: (value: string) => string) {
  if (!reading) return tag || '—';
  if (isMeasured(reading)) {
    return `${words(reading.value)} · ${MEASURE_STATE_LABEL[reading.state]}`;
  }
  const state = MEASURE_STATE_LABEL[reading.state];
  return reading.reason_text ? `${state}: ${reading.reason_text}` : state;
}

function Compare({
  data,
  busy,
  onCompare,
}: {
  data: AudioSummary;
  busy: boolean;
  onCompare: (what: MeasureWhat) => void;
}) {
  const { tracks: tagged, compared, tempo, key } = data.tagged;
  const done = compared >= Math.min(tagged, COMPARE_LIMIT);
  return (
    <Stack gap="xs" align="flex-start">
      <Title order={4}>Check against your own tags</Title>
      <Text size="sm">
        Measures up to 500 tracks that already have a BPM or a key, and compares. Your tags are not
        changed and nothing is proposed.
      </Text>
      {!done && (
        <Button
          variant="default"
          disabled={!!data.job || !data.programs.tempo.available || busy}
          onClick={() => onCompare('tagged')}
        >
          Compare with my tags
        </Button>
      )}
      {compared > 0 && (
        <>
          <Text size="sm">
            Tempo: {tempo.same.toLocaleString()} the same, {tempo.half_or_double.toLocaleString()}{' '}
            half or double, {tempo.different.toLocaleString()} different,{' '}
            {tempo.unknown.toLocaleString()} could not tell.
          </Text>
          <Text size="sm">
            Key: {key.same.toLocaleString()} the same, {key.related.toLocaleString()} related,{' '}
            {key.different.toLocaleString()} different, {key.unknown.toLocaleString()} could not
            tell.
          </Text>
          <Text size="sm">
            Expect about 85 in 100 tempos to be the same, half or double, and about half the keys to
            be the same. If yours are well below that, listen to a few before approving measured
            values. Your tags may be wrong too.
          </Text>
        </>
      )}
    </Stack>
  );
}
