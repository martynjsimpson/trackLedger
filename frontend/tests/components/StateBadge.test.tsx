import { MantineProvider } from '@mantine/core';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';

import type { CheckState } from '../../src/api';
import { StateBadge, stateLabel } from '../../src/components/StateBadge';

// Rendered through react-dom/server, so these run with no DOM. That is what
// keeps jsdom and a testing library out of the dependency list; anything
// needing real events or layout would need both, and that is an
// architectural decision rather than a test-writing one.

const STATES: CheckState[] = ['ok', 'degraded', 'failed', 'unknown'];

function render(state: CheckState): string {
  return renderToStaticMarkup(
    <MantineProvider>
      <StateBadge state={state} />
    </MantineProvider>,
  );
}

describe('StateBadge', () => {
  it('carries a text label for every state, never colour alone', () => {
    // PRD.md §7 requires non-colour status indicators. A badge that conveys
    // its state only through colour is unreadable with any form of colour
    // vision deficiency, and in a greyscale screenshot pasted into a bug
    // report.
    for (const state of STATES) {
      expect(render(state)).toContain(stateLabel(state));
    }
  });

  it('gives every state its own glyph', () => {
    const glyphs = STATES.map((state) => {
      const match = /aria-hidden="true">([^<]+)</.exec(render(state));
      return match?.[1];
    });
    expect(glyphs.every((glyph) => typeof glyph === 'string' && glyph.length > 0)).toBe(true);
    expect(new Set(glyphs).size).toBe(STATES.length);
  });

  it('never renders unknown as a pass', () => {
    // "Unknown is a valid answer" (PRD.md §4) and must never be presented as
    // a pass. Collapsing the two is the specific mistake this guards.
    expect(render('unknown')).toContain('Unknown');
    expect(render('unknown')).not.toContain(stateLabel('ok'));
  });

  it('labels the badge for assistive technology', () => {
    expect(render('failed')).toContain('aria-label="Status: Failed"');
  });
});
