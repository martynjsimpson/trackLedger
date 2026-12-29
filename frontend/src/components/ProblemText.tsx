import { Stack, Text } from '@mantine/core';
import type { MetadataProblem } from '../api';
import { fieldLabel } from './proposalText';

/** One problem with one value, in the server's words. */
export function ProblemText({ problem }: { problem: MetadataProblem }) {
  return (
    <Stack gap={0} style={{ overflowWrap: 'anywhere' }}>
      {/* An unclear credit is about the artist and title together, shown above. */}
      {problem.kind !== 'credit' && (
        <Text size="sm">
          {fieldLabel(problem.field)}: <b>{problem.value ?? 'empty'}</b>
        </Text>
      )}
      <Text size="xs" c="dimmed">
        {problem.reason_text}
      </Text>
    </Stack>
  );
}
