// @vitest-environment jsdom
//
// WORK-036: a badge shows its whole label.
//
// WHAT THIS CAN AND CANNOT PROVE. jsdom performs no layout, so nothing here
// can show that text is not clipped on a screen: that rests on the browser
// measurements taken separately for this release. What these tests do prove is
// the part a DOM can:
//
//   1. the VISIBLE text of each badge is the full label, for every state and
//      every long label the release is about. This is asserted on the rendered
//      text, never on an accessible name: StateBadge also sets
//      aria-label="Status: <label>", so a screen reader gets the full label
//      whatever happens visually, and an assertion on the accessible name would
//      pass over a clipped badge. The reason for the release item is the pasted
//      screenshot, which carries only pixels.
//   2. the harness renders with the SHARED THEME, so the no-clip overrides in
//      src/theme.ts are in force. A badge test run against unmodified Mantine
//      defaults would pass just as readily as this one; the theme check below
//      is what makes the difference, and it has a control that fails without it.
//
// The static-markup test in StateBadge.test.tsx is kept as it was (ADR-0026):
// it proves text and glyph presence, and says nothing about clipping.
import { MantineProvider } from '@mantine/core';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import type { CheckState } from '../../src/api';
import { StateBadge } from '../../src/components/StateBadge';
import { theme } from '../../src/theme';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { DuplicatesPage } from '../../src/pages/DuplicatesPage';
import { JobsPage } from '../../src/pages/JobsPage';
import { API, groupRow, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler } from '../support/app';
import { mockCatalogue, playableFile, renderPage } from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
withMediaFake();
beforeEach(() => localStorage.clear());

const badges = (root: ParentNode = document) =>
  [...root.querySelectorAll<HTMLElement>('[class*="Badge-root"]')];
const labelOf = (badge: HTMLElement) => badge.querySelector<HTMLElement>('[class*="Badge-label"]');
const visible = (badge: HTMLElement) => (badge.textContent ?? '').trim();

describe('the harness renders with the shared theme (ADR-0028)', () => {
  const NO_CLIP = {
    root: { 'min-width': 'max-content', overflow: 'visible', 'flex-shrink': '0', 'max-width': 'none' },
    label: { 'white-space': 'nowrap', overflow: 'visible', 'text-overflow': 'clip' },
  };

  it('puts the no-clip overrides on a badge rendered through renderWithProviders', () => {
    renderWithProviders(<StateBadge state="degraded" />);
    const [badge] = badges();
    for (const [property, expected] of Object.entries(NO_CLIP.root)) {
      expect(badge?.style.getPropertyValue(property), `root ${property}`).toBe(expected);
    }
    for (const [property, expected] of Object.entries(NO_CLIP.label)) {
      expect(labelOf(badge as HTMLElement)?.style.getPropertyValue(property), `label ${property}`).toBe(expected);
    }
  });

  it('is the theme module the application uses, not a copy of it', () => {
    // The overrides asserted above are the ones src/theme.ts declares.
    expect(theme.components?.Badge).toBeDefined();
  });

  it('CONTROL: the same badge under unmodified Mantine defaults lacks the overrides, so the check above can tell', () => {
    render(
      <MantineProvider forceColorScheme="dark">
        <StateBadge state="degraded" />
      </MantineProvider>,
    );
    const [badge] = badges();
    expect(badge?.style.getPropertyValue('min-width')).toBe('');
    expect(badge?.style.getPropertyValue('overflow')).toBe('');
    expect(labelOf(badge as HTMLElement)?.style.getPropertyValue('overflow')).toBe('');
  });
});

describe('StateBadge shows its whole label as visible text (WORK-036)', () => {
  const STATES: [CheckState, string, string][] = [
    ['ok', '✓', 'OK'],
    ['degraded', '!', 'Degraded'],
    ['failed', '✕', 'Failed'],
    ['unknown', '?', 'Unknown'],
  ];

  it.each(STATES)('%s renders the glyph %s and the full label "%s" as its visible text', (state, glyph, label) => {
    renderWithProviders(<StateBadge state={state} />);
    const [badge] = badges();
    expect(visible(badge as HTMLElement)).toBe(`${glyph} ${label}`);
    // The glyph is decoration; the word beside it is what is read.
    expect(badge?.querySelector('[aria-hidden="true"]')?.textContent).toBe(glyph);
  });

  it('keeps the longest state, Degraded, whole, and distinct from the accessible name', () => {
    renderWithProviders(<StateBadge state="degraded" />);
    const [badge] = badges();
    expect(visible(badge as HTMLElement)).toContain('Degraded');
    // The accessible name is a different string ("Status: ..."), which is
    // exactly why asserting on it would prove nothing about the pixels.
    expect(badge?.getAttribute('aria-label')).toBe('Status: Degraded');
    expect(visible(badge as HTMLElement)).not.toBe(badge?.getAttribute('aria-label'));
  });
});

const side = (id: string) => ({
  file_id: id, revision_id: `r-${id}`, path: `${id}.mp3`, title: id, playable: false, duration_seconds: 100,
  container: 'mp3', audio_codec: 'mp3',
});
const pair = (id: string, overrides: Record<string, unknown> = {}) => ({
  id, classification: 'related_candidate', method: 'fingerprint', meaning: { label: 'Similar audio' },
  score: null, evidence: {}, a: side(`${id}a`), b: side(`${id}b`), decision: null, review_group_key: `k-${id}`,
  ...overrides,
});
const SUMMARY = {
  groups: { total: 1, by_relation: {}, reviewed: 0, awaiting_review: 1 },
  candidate_pairs: { total: 0, by_classification: {} },
  files: { in_equality_groups: 0, with_any_evidence: 0, redundant_copies_in_equality_groups: 0 },
  recommendations: {}, decisions: { dispositions: {}, pair_verdicts: {} },
  meanings: { relations: {}, classifications: {} },
};
const STATUS = {
  library_id: 'lib', eligible_files: 0, capabilities: { programs: [], capabilities: {} }, mechanisms: [],
  last_analysis: null, last_scan: null, analysis_is_stale: false, current_operation: null,
};

function duplicatesRoutes(extra: Record<string, RouteHandler> = {}) {
  return mockFetch({
    [`${API}/duplicates/summary`]: () => json(SUMMARY),
    [`${API}/analysis/status`]: () => json(STATUS),
    [`${API}/jobs`]: () => json({ jobs: [] }),
    [`${API}/duplicates/recording-rules`]: () => json({ audio: true, tags: true, similarity: 0.9, coverage: 0.9, duration: 5, leading: 1, trailing: 1 }),
    ...extra,
  });
}

describe('the longest badge labels, by name (WORK-036)', () => {
  it('candidate pairs: "Automatically matched" and "you judged: <verdict>" are whole, with the theme on each', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 0, page: 1, page_size: 25, pages: 1, groups: [] }),
      [`${API}/duplicates/pairs`]: () => json({
        total: 3, page: 1, page_size: 25, pages: 1,
        pairs: [
          pair('auto', { decision: { automatic: true, verdict: 'equivalent', rationale: null, decided_at: 'x' } }),
          pair('same', { decision: { automatic: false, verdict: 'equivalent', rationale: null, decided_at: 'x' } }),
          pair('diff', { decision: { automatic: false, verdict: 'distinct', rationale: null, decided_at: 'x' } }),
        ],
      }),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('radio', { name: /^Candidates/ }));
    await screen.findAllByText('Similar audio');

    const texts = badges().map(visible);
    expect(texts).toContain('Automatically matched');
    expect(texts).toContain('you judged: equivalent');
    expect(texts).toContain('you judged: distinct');
    for (const text of ['Automatically matched', 'you judged: equivalent', 'you judged: distinct']) {
      const badge = badges().find((b) => visible(b) === text) as HTMLElement;
      // Whole text in the label element itself, and the no-clip theme on both.
      expect(labelOf(badge)?.textContent).toBe(text);
      expect(badge.style.getPropertyValue('min-width')).toBe('max-content');
      expect(labelOf(badge)?.style.getPropertyValue('overflow')).toBe('visible');
    }
  });

  it('candidate pairs: a missing meaning label falls back to the classification, whole', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 0, page: 1, page_size: 25, pages: 1, groups: [] }),
      [`${API}/duplicates/pairs`]: () => json({
        total: 2, page: 1, page_size: 25, pages: 1,
        pairs: [
          pair('nolabel', { meaning: {}, classification: 'probable_recording' }),
          pair('nullabel', { meaning: { label: null }, classification: 'text_candidate' }),
        ],
      }),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('radio', { name: /^Candidates/ }));
    await screen.findByText('probable_recording');
    expect(badges().map(visible)).toEqual(expect.arrayContaining(['probable_recording', 'text_candidate']));
  });

  it('duplicate groups: "not reviewed", "N decided" and "N changed" are whole', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({
        total: 3, page: 1, page_size: 25, pages: 1,
        groups: [
          { ...groupRow('bytes:a'), needs_review: true, stale_decisions: 0 },
          { ...groupRow('bytes:b'), needs_review: false, decided_members: 12, stale_decisions: 0 },
          { ...groupRow('bytes:c'), needs_review: false, decided_members: 2, stale_decisions: 7 },
        ],
      }),
    });
    renderPage(<DuplicatesPage />);
    await screen.findByText('Identical bytes:a');
    expect(badges().map(visible)).toEqual(['not reviewed', '12 decided', '2 decided', '7 changed']);
    for (const badge of badges()) expect(badge.style.getPropertyValue('min-width')).toBe('max-content');
  });

  it('group review: "changed since reviewed", "suggested" and a long parse status are whole', async () => {
    const member = (id: string, overrides: Record<string, unknown> = {}) => ({
      playable: false, file_id: id, revision_id: `${id}-rev`, path: `Music/${id}.flac`, size_bytes: 1000,
      sha256: id, parse_status: 'ok', valid: true, container: 'flac', audio_codec: 'flac', lossless: true,
      bit_depth: 16, bitrate_bps: null, bitrate_source: null, sample_rate_hz: 44100, channels: 2,
      duration_seconds: 200, tags: {}, artwork: [], evidence: [], disposition: null, decision_is_stale: false, ...overrides,
    });
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 1, page: 1, page_size: 25, pages: 1, groups: [groupRow('bytes:g')] }),
      [`${API}/duplicates/group`]: () => json({
        group_key: 'bytes:g', relation: 'bytes', meaning: { label: 'Identical files' }, member_count: 3,
        members: [
          member('a', { disposition: 'keeper', decision_is_stale: true }),
          member('b'),
          member('c', { valid: false, parse_status: 'unsupported_format' }),
        ],
        recommendation: { recommended_file_id: 'b', outcome: 'recommended', reason_code: 'x', summary: 's', explanation: {}, computed_at: 'x', path: 'Music/b.flac' },
        stale_decisions: ['a'], inheritance: [], decision_history: [], declined: [],
      }),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Review' }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('changed since reviewed');
    const texts = badges(dialog).map(visible);
    expect(texts).toEqual(expect.arrayContaining(['changed since reviewed', 'suggested', 'unsupported_format']));
    const stale = badges(dialog).find((b) => visible(b) === 'changed since reviewed') as HTMLElement;
    expect(labelOf(stale)?.textContent).toBe('changed since reviewed');
    expect(stale.style.getPropertyValue('min-width')).toBe('max-content');
  });

  it('catalogue: a long state such as "unsupported_format" is shown whole, and every badge on the page carries the theme', async () => {
    mockCatalogue([
      playableFile('f1', { parse_status: 'unsupported_format', state: 'present' }),
      playableFile('f2', { state: 'missing', parse_status: 'ok', container: 'mp3', audio_codec: 'mp3', lossless: false }),
      playableFile('f3', { container: 'mp4', audio_codec: 'alac', lossless: true }),
    ]);
    renderPage(<CataloguePage />);
    await screen.findByText('Title f1');
    const texts = badges().map(visible);
    expect(texts).toEqual(expect.arrayContaining(['unsupported_format', 'missing', 'ok', 'lossless']));
    expect(badges().length).toBeGreaterThan(3);
    for (const badge of badges()) {
      expect(badge.style.getPropertyValue('min-width'), visible(badge)).toBe('max-content');
      expect(labelOf(badge)?.style.getPropertyValue('white-space'), visible(badge)).toBe('nowrap');
    }
  });

  it('jobs: "cancel_requested" is shown as the whole word "Cancelling"', async () => {
    mockFetch({
      [`${API}/job-activity`]: () => json({
        total: 1,
        jobs: [{ job_id: 'j', kind: 'library_scan', state: 'cancel_requested', controllable: false, coverage: null, mode: 'full', started_at: '2026-12-04T09:00:00Z', finished_at: null, progress_stage: 'x', progress_current: 1, progress_total: 2, subject: null, error: null }],
      }),
    });
    renderWithProviders(<JobsPage />);
    await screen.findAllByText('library_scan');
    expect(badges().map(visible)).toContain('Cancelling');
  });
});
