import { Stack, Text } from '@mantine/core';
import type { MetadataProblem } from '../api';
import { fieldLabel } from './proposalText';

/** One problem with one value, in the server's words. */
export function ProblemText({ problem }: { problem: MetadataProblem }) {
  return (
    <Stack gap={0} style={{ overflowWrap: 'anywhere' }}>
      <Text size="sm">
        {fieldLabel(problem.field)}: <b>{problem.value ?? 'empty'}</b>
      </Text>
      <Text size="xs" c="dimmed">
        {problem.reason_text}
      </Text>
      {problem.reason === 'wrong_encoding' && problem.other && (
        <Text size="xs">Should read: {problem.other}</Text>
      )}
    </Stack>
  );
}
