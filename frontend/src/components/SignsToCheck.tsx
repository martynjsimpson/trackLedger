import { Alert, Card, SimpleGrid, Stack, Text, UnstyledButton } from '@mantine/core';
import type { AudioSummary, SignName, SignState } from '../api';
import { SIGN_STATE_LABEL, SIGNS } from './qualityText';
import { useAudioSummary } from './useAudioSummary';

/** The Overview's signs of poor audio. Each figure opens the files it counts. */
export function SignsToCheck({ onOpen }: { onOpen: (quality: string) => void }) {
  const { data, error } = useAudioSummary();
  return (
    <Stack gap="xs" component="section" aria-label="Signs to check">
      <Text size="sm" fw={600} c="dimmed" tt="uppercase">
        Signs to check
      </Text>
      {error && (
        <Alert color="red" title="Could not load the signs to check">
          {error.message}
        </Alert>
      )}
      {data && <SignCards quality={data.quality} onOpen={onOpen} />}
    </Stack>
  );
}

/** One card for each sign, also shown under the Audio tab's own heading. */
export function SignCards({
  quality,
  onOpen,
}: {
  quality: AudioSummary['quality'];
  onOpen: (quality: string) => void;
}) {
  return (
    <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
      {SIGNS.map((sign) => (
        <SignCard
          key={sign.key}
          name={sign.key}
          title={sign.title}
          quality={quality}
          onOpen={onOpen}
        />
      ))}
    </SimpleGrid>
  );
}

type Line = Exclude<SignState, 'sign'>;

const LINES = Object.keys(SIGN_STATE_LABEL) as Line[];
// With no sign to lead with, what could not be told comes first.
const HIGH_SOUND_LINES: Line[] = ['unknown', 'none', 'failed', 'not_checked'];

function SignCard({
  name,
  title,
  quality,
  onOpen,
}: {
  name: SignName;
  title: string;
  quality: AudioSummary['quality'];
  onOpen: (quality: string) => void;
}) {
  const counts = quality[name];
  const signs = name === 'clipping' ? quality.clipping.sign : null;
  const done = (signs ?? 0) + counts.none + counts.unknown;
  // A check that failed was still made, so it is coverage to report.
  const tried = done + counts.failed + counts.unavailable > 0;
  const noLossless = name === 'transcode' && counts.total === 0 && quality.clipping.total > 0;
  const shown = tried
    ? (signs === null ? HIGH_SOUND_LINES : LINES).filter((state) => counts[state] > 0 || (state === 'none' && done > 0))
    : [];
  return (
    <Card withBorder radius="md" padding="md" role="group" aria-label={title}>
      <Stack gap={6} align="flex-start">
        <Text size="xs" c="dimmed" tt="uppercase" fw={600} lh={1.2}>
          {title}
        </Text>
        {tried ? (
          <>
            {/* With no file checked, a zero would read as nothing found. */}
            {signs !== null && signs > 0 ? (
              <UnstyledButton onClick={() => onOpen(`${name}:sign`)}>
                <Text fz={32} fw={700} lh={1}>
                  {signs.toLocaleString()}
                </Text>
                <Text size="xs" c="indigo">
                  View these files →
                </Text>
              </UnstyledButton>
            ) : (
              signs !== null &&
              done > 0 && (
                <Text fz={32} fw={700} lh={1}>
                  0
                </Text>
              )
            )}
            <Text size="sm">
              Checked {done.toLocaleString()} of {counts.total.toLocaleString()}{' '}
              {name === 'transcode' ? 'lossless files' : 'files'}
            </Text>
          </>
        ) : (
          <Text size="sm" c="dimmed">
            {noLossless
              ? 'No lossless files.'
              : quality.available
                ? 'Not checked yet'
                : 'Not available'}
          </Text>
        )}
        {shown.map((state) => (
          <UnstyledButton
            key={state}
            disabled={counts[state] === 0}
            onClick={() => onOpen(`${name}:${state}`)}
          >
            <Text size="sm" c={counts[state] === 0 ? 'dimmed' : 'indigo'}>
              {SIGN_STATE_LABEL[state]}: {counts[state].toLocaleString()}
            </Text>
          </UnstyledButton>
        ))}
      </Stack>
    </Card>
  );
}
