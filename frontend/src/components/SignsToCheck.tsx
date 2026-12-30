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

const LINES = Object.keys(SIGN_STATE_LABEL) as Exclude<SignState, 'sign'>[];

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
  const done = counts.sign + counts.none + counts.unknown;
  const noLossless = name === 'transcode' && counts.total === 0 && quality.clipping.total > 0;
  // With nothing checked there is no figure to give, and a zero would read as one.
  const shown = LINES.filter((state) =>
    done === 0
      ? (state === 'failed' || state === 'unavailable') && counts[state] > 0
      : state === 'none' || counts[state] > 0,
  );
  return (
    <Card withBorder radius="md" padding="md" role="group" aria-label={title}>
      <Stack gap={6} align="flex-start">
        <Text size="xs" c="dimmed" tt="uppercase" fw={600} lh={1.2}>
          {title}
        </Text>
        {done > 0 ? (
          <>
            {counts.sign > 0 ? (
              <UnstyledButton onClick={() => onOpen(`${name}:sign`)}>
                <Text fz={32} fw={700} lh={1}>
                  {counts.sign.toLocaleString()}
                </Text>
                <Text size="xs" c="indigo">
                  View these files →
                </Text>
              </UnstyledButton>
            ) : (
              <Text fz={32} fw={700} lh={1}>
                0
              </Text>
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
