import { Table, Text, UnstyledButton } from '@mantine/core';
import type { PathNotes, PathStatus, PathTemplate } from '../api';
import { STATUS_WORDS } from './namingText';

export const WRAP = { overflowWrap: 'anywhere' } as const;

export interface PathRow {
  key: string;
  current: string;
  projected: string | null;
  status: PathStatus;
  notes: PathNotes;
  /** The made-up tags behind a sample row. */
  tags?: string;
  onOpen?: () => void;
}

function noteWords(notes: PathNotes, fallbacks: PathTemplate['fallbacks']): string[] {
  const words = notes.fallbacks.map((name) => {
    const used = (fallbacks as Record<string, string>)[name];
    return `No ${name} tag: used ${used ?? 'the fallback'}`;
  });
  // Most tracks have no guests or version, so saying so on each row tells nothing.
  const missing = notes.left_out.filter((name) => name !== 'guests' && name !== 'version');
  if (missing.length > 0) words.push(`Left out, as there is none: ${missing.join(', ').replaceAll('_', ' ')}`);
  if (notes.shortened) words.push('Shortened');
  return words;
}

/**
 * Current and projected path side by side. The layout is fixed and paths break
 * anywhere, so all three columns fit a phone without scrolling sideways.
 */
export function PathTable({ rows, fallbacks }: { rows: PathRow[]; fallbacks: PathTemplate['fallbacks'] }) {
  return (
    <Table layout="fixed" fz="xs" verticalSpacing="xs" horizontalSpacing="xs">
      <Table.Thead>
        <Table.Tr>
          <Table.Th w="39%">Now</Table.Th>
          <Table.Th w="39%">Would be</Table.Th>
          <Table.Th w="22%">Result</Table.Th>
        </Table.Tr>
      </Table.Thead>
      <Table.Tbody>
        {rows.map((row) => (
          <Table.Tr key={row.key} style={{ verticalAlign: 'top' }}>
            <Table.Td style={WRAP}>
              {row.tags && (
                <Text size="xs" c="dimmed">
                  Tags: {row.tags}
                </Text>
              )}
              {row.onOpen ? (
                <UnstyledButton onClick={row.onOpen} aria-label={`Details of ${row.current}`}>
                  <Text size="xs" c="indigo.3" style={WRAP}>
                    {row.current}
                  </Text>
                </UnstyledButton>
              ) : (
                <Text size="xs">{row.current}</Text>
              )}
            </Table.Td>
            <Table.Td style={WRAP}>
              <Text size="xs" c={row.status === 'unchanged' ? 'dimmed' : undefined}>
                {row.projected ?? 'Stays where it is'}
              </Text>
              {noteWords(row.notes, fallbacks).map((note) => (
                <Text key={note} size="xs" c="yellow">
                  {note}
                </Text>
              ))}
            </Table.Td>
            <Table.Td>
              <Text size="xs" fw={600} c={row.status === 'clash' ? 'red' : undefined}>
                {STATUS_WORDS[row.status]}
              </Text>
            </Table.Td>
          </Table.Tr>
        ))}
      </Table.Tbody>
    </Table>
  );
}
