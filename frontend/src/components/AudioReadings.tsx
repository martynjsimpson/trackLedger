import { Button, Group, Stack, Text, Title } from '@mantine/core';
import type { MetadataDetail, Reading } from '../api';
import { formatClock } from '../playback/describe';
import { useKeyWords } from './keyText';
import { isMeasured, MEASURE_STATE_LABEL, tempoWords } from './measuredText';
import type { Answering } from './MetadataAnswers';

/** What was measured from one track's audio, with the other values it could be. */
export function AudioReadings({ data, answering }: { data: MetadataDetail; answering: Answering }) {
  const keyWords = useKeyWords();
  const rows = (
    [
      { field: 'bpm', label: 'Tempo', reading: data.measured?.tempo ?? null },
      { field: 'musical_key', label: 'Key', reading: data.measured?.key ?? null },
    ] as const
  ).filter((row) => row.reading !== null || !data.current[row.field]);
  if (rows.length === 0) return null;

  return (
    <Stack gap="xs" role="group" aria-label="From the audio">
      <Title order={5}>From the audio</Title>
      {rows.map(({ field, label, reading }) => {
        const answer = data.answers.fields[field];
        // A value typed for an earlier version of the file no longer stands.
        const settled = !!answer && (answer.locked || !answer.needs_look);
        const open = !data.current[field] && !settled;
        return (
          <ReadingText
            key={field}
            label={label}
            field={field}
            reading={reading}
            words={field === 'bpm' ? tempoWords : keyWords}
            wholeOnly={data.file.container === 'mp4'}
            use={open ? (value) => answering.answer({ answer: 'value', field, value }) : null}
            busy={answering.busy}
          />
        );
      })}
    </Stack>
  );
}

function ReadingText({
  label,
  field,
  reading,
  words,
  wholeOnly,
  use,
  busy,
}: {
  label: string;
  field: 'bpm' | 'musical_key';
  reading: Reading | null;
  words: (value: string) => string;
  /** The file can only hold a tempo that is a whole number. */
  wholeOnly: boolean;
  /** Null where the tag, a typed value or a lock already settles the field. */
  use: ((value: string) => void) | null;
  busy: boolean;
}) {
  if (!reading || !isMeasured(reading)) {
    return (
      <Text size="sm">
        {label}:{' '}
        {!reading || reading.state === 'not_measured'
          ? 'Not measured yet.'
          : (reading.reason_text ?? MEASURE_STATE_LABEL[reading.state])}
      </Text>
    );
  }
  const tempo = field === 'bpm';
  const others = (tempo ? [reading.half, reading.double] : [reading.related]).filter(
    (value): value is string => !!value,
  );
  const refused = (value: string) => tempo && wholeOnly && !Number.isInteger(Number(value));
  return (
    <Stack gap={4}>
      <Text size="sm">
        {label}: {words(reading.value)}
        {tempo && ' BPM'} · {MEASURE_STATE_LABEL[reading.state]}
      </Text>
      {others.length > 0 && (
        <Text size="sm">It could also be {others.map(words).join(' or ')}.</Text>
      )}
      {use && (
        <>
          <Group gap="xs">
            {others
              .filter((value) => !refused(value))
              .map((value) => (
                <Button
                  key={value}
                  size="compact-xs"
                  variant="light"
                  disabled={busy}
                  // The brackets are for reading; the request holds the standard name.
                  onClick={() => use(value)}
                >
                  Use {tempo ? words(value) : value}
                </Button>
              ))}
          </Group>
          {others.some(refused) && (
            <Text size="xs" c="dimmed">
              An M4A file can only hold a whole number.
            </Text>
          )}
        </>
      )}
      {reading.from !== null && reading.seconds !== null && (
        <Text size="xs" c="dimmed">
          Measured from {formatClock(reading.from)} to {formatClock(reading.from + reading.seconds)}{' '}
          of the track. Method {reading.algorithm} {reading.version}.
        </Text>
      )}
    </Stack>
  );
}
