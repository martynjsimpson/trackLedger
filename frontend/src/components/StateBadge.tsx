import { Badge, type MantineColor } from '@mantine/core';
import type { CheckState } from '../api';

/**
 * Status indicator.
 *
 * **Never colour alone.** Each state carries a distinct glyph and its own text
 * label, so the indicator is readable with any form of colour vision and in a
 * screenshot pasted into a bug report. `PRD.md` §7 requires non-colour status
 * indicators and targets WCAG 2.2 AA for core flows.
 */

const PRESENTATION: Record<CheckState, { colour: MantineColor; glyph: string; label: string }> = {
  ok: { colour: 'teal', glyph: '✓', label: 'OK' },
  degraded: { colour: 'yellow', glyph: '!', label: 'Degraded' },
  failed: { colour: 'red', glyph: '✕', label: 'Failed' },
  // Deliberately distinct from both pass and fail. "Unknown is a valid answer"
  // (PRD.md §4 invariant 5) and must never be rendered as a pass.
  unknown: { colour: 'gray', glyph: '?', label: 'Unknown' },
};

export function StateBadge({ state }: { state: CheckState }) {
  const { colour, glyph, label } = PRESENTATION[state];
  return (
    <Badge color={colour} variant="light" radius="sm" aria-label={`Status: ${label}`}>
      <span aria-hidden="true">{glyph}</span> {label}
    </Badge>
  );
}

export function stateLabel(state: CheckState): string {
  return PRESENTATION[state].label;
}
