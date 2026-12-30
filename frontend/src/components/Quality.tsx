import { Stack, Text } from '@mantine/core';
import type { Quality } from '../api';
import { measurements, methodWords, notChecked, signLines } from './qualityText';
import { useAudioSummary } from './useAudioSummary';

/** Only the summary says whether a reading never made could be made now. */
function useCanCheck(quality: Quality) {
  return useAudioSummary(notChecked(quality)).data?.quality.available ?? true;
}

/** What the signs of poor audio say about one file, with the figures behind them. */
export function QualityWords({ quality }: { quality: Quality }) {
  const method = methodWords(quality);
  const figures = measurements(quality);
  const available = useCanCheck(quality);
  return (
    <Stack gap={4}>
      {signLines(quality, 'full', available).map((line) => (
        <Text key={line.words} size="sm" c={line.sign ? 'yellow.4' : undefined}>
          {line.words}
        </Text>
      ))}
      {method && (
        <Text size="xs" c="dimmed">
          {method}
        </Text>
      )}
      {figures.length > 0 && (
        <details>
          <summary style={{ cursor: 'pointer', fontSize: 12 }}>Measurements</summary>
          <Stack gap={2} mt={6}>
            {figures.map(([label, value]) => (
              <Text key={label} size="xs" c="dimmed">
                {label}: {value}
              </Text>
            ))}
          </Stack>
        </details>
      )}
    </Stack>
  );
}

/** The same in a line, beside a copy being compared. No copy is marked as the better one. */
export function QualityShort({ quality }: { quality: Quality }) {
  const available = useCanCheck(quality);
  return (
    <Text fz="xs" c="dimmed">
      {signLines(quality, 'short', available).map((line, index) => (
        <span key={line.words}>
          {index > 0 && ' · '}
          <Text span inherit c={line.sign ? 'yellow.4' : undefined}>
            {line.words}
          </Text>
        </span>
      ))}
    </Text>
  );
}
