// @vitest-environment jsdom
//
// WORK-039: the four badge states 0.3.10 could not reach, each rendered whole.
//
// WHERE EACH STATE COMES FROM. Three of the four are review decisions held in
// the database, which no fixture file can carry, so they are established against
// a real database by backend/tests/test_badge_state_reach.py (automatic, owner
// verdict, stale) and read back through the real API. Their payload fields,
// `decision.automatic`, `decision.verdict`, `decision_is_stale`, are exactly
// what the payloads below carry. The fourth, "Degraded", is not reachable from
// any stack at all: no backend check returns it (see that test's docstring), so
// the payload here is the only way to put it on a page, and it is the shape the
// API's own aggregate would send.
//
// What a DOM can show is what this asserts: each label is the badge's whole
// visible text, inside the label element, with the no-clip theme on both the
// root and the label. Whether those declarations hold at 390 pixels is the
// browser check recorded in the changelog, because jsdom performs no layout.
import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { DuplicatesPage } from '../../src/pages/DuplicatesPage';
import { SettingsPage } from '../../src/pages/SettingsPage';
import { API, groupRow, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler } from '../support/app';
import { renderPage } from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
withMediaFake();
beforeEach(() => localStorage.clear());

const badges = (root: ParentNode = document) =>
  [...root.querySelectorAll<HTMLElement>('[class*="Badge-root"]')];
const labelOf = (badge: HTMLElement) => badge.querySelector<HTMLElement>('[class*="Badge-label"]');
const visible = (badge: HTMLElement) => (badge.textContent ?? '').trim();
const byText = (text: string, root: ParentNode = document) =>
  badges(root).find((b) => visible(b) === text) as HTMLElement;

/** Whole text in the label element itself, and the no-clip declarations on root and label. */
function expectWhole(badge: HTMLElement | undefined, text: string) {
  expect(badge, `a badge reading "${text}"`).toBeDefined();
  const el = badge as HTMLElement;
  expect(labelOf(el)?.textContent).toBe(text);
  expect(el.style.getPropertyValue('min-width')).toBe('max-content');
  expect(el.style.getPropertyValue('flex-shrink')).toBe('0');
  expect(el.style.getPropertyValue('overflow')).toBe('visible');
  expect(labelOf(el)?.style.getPropertyValue('white-space')).toBe('nowrap');
  expect(labelOf(el)?.style.getPropertyValue('overflow')).toBe('visible');
  expect(labelOf(el)?.style.getPropertyValue('text-overflow')).toBe('clip');
}

const side = (id: string) => ({
  file_id: id, revision_id: `r-${id}`, path: `${id}.mp3`, title: id, playable: false, duration_seconds: 100,
  container: 'mp3', audio_codec: 'mp3',
});
const pair = (id: string, decision: Record<string, unknown> | null) => ({
  id, classification: 'probable_recording', method: 'fingerprint', meaning: { label: 'Same recording' },
  score: 0.93, evidence: {}, a: side(`${id}a`), b: side(`${id}b`), decision, review_group_key: `k-${id}`,
});
const decision = (automatic: boolean, verdict: string) => ({
  automatic, verdict, rationale: null, decided_at: '2026-12-06T09:00:00Z',
});

function duplicatesRoutes(extra: Record<string, RouteHandler>) {
  return mockFetch({
    [`${API}/duplicates/summary`]: () => json({
      groups: { total: 1, by_relation: {}, reviewed: 0, awaiting_review: 1 },
      candidate_pairs: { total: 0, by_classification: {} },
      files: { in_equality_groups: 0, with_any_evidence: 0, redundant_copies_in_equality_groups: 0 },
      recommendations: {}, decisions: { dispositions: {}, pair_verdicts: {} },
      meanings: { relations: {}, classifications: {} },
    }),
    [`${API}/analysis/status`]: () => json({
      library_id: 'lib', eligible_files: 0, capabilities: { programs: [], capabilities: {} }, mechanisms: [],
      last_analysis: null, last_scan: null, analysis_is_stale: false, current_operation: null,
    }),
    [`${API}/jobs`]: () => json({ jobs: [] }),
    [`${API}/duplicates/recording-rules`]: () => json({ audio: true, tags: true, similarity: 0.9, coverage: 0.9, duration: 5, leading: 1, trailing: 1 }),
    ...extra,
  });
}

describe('an automatically matched pair, a pair the owner judged', () => {
  it('shows "Automatically matched" for an automatic decision and "you judged: <verdict>" for the owner, whatever the verdict', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 0, page: 1, page_size: 25, pages: 1, groups: [] }),
      [`${API}/duplicates/pairs`]: () => json({
        total: 4, page: 1, page_size: 25, pages: 1,
        pairs: [
          pair('auto', decision(true, 'equivalent')),
          pair('same', decision(false, 'equivalent')),
          pair('diff', decision(false, 'distinct')),
          pair('open', null),
        ],
      }),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('radio', { name: /^Candidates/ }));
    await screen.findAllByText('Same recording');

    expectWhole(byText('Automatically matched'), 'Automatically matched');
    expectWhole(byText('you judged: equivalent'), 'you judged: equivalent');
    expectWhole(byText('you judged: distinct'), 'you judged: distinct');
    // An undecided pair carries neither, and an owner's verdict is never
    // presented as automatic or the reverse.
    const texts = badges().map(visible);
    expect(texts.filter((t) => t === 'Automatically matched')).toHaveLength(1);
    expect(texts.filter((t) => t.startsWith('you judged'))).toHaveLength(2);
  });
});

describe('a file whose review has gone stale', () => {
  it('shows "changed since reviewed" only on the member whose decision is stale', async () => {
    const member = (id: string, overrides: Record<string, unknown> = {}) => ({
      playable: false, file_id: id, revision_id: `${id}-rev`, path: `Music/${id}.flac`, size_bytes: 1000,
      sha256: id, parse_status: 'ok', valid: true, container: 'flac', audio_codec: 'flac', lossless: true,
      bit_depth: 16, bitrate_bps: null, bitrate_source: null, sample_rate_hz: 44100, channels: 2,
      duration_seconds: 200, tags: {}, artwork: [], evidence: [], disposition: null, decision_is_stale: false, ...overrides,
    });
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 1, page: 1, page_size: 25, pages: 1, groups: [{ ...groupRow('bytes:g'), stale_decisions: 1, needs_review: false, decided_members: 1 }] }),
      [`${API}/duplicates/group`]: () => json({
        group_key: 'bytes:g', relation: 'bytes', meaning: { label: 'Identical files' }, member_count: 2,
        members: [member('a', { disposition: 'keeper' }), member('b', { disposition: 'unwanted', decision_is_stale: true })],
        recommendation: null, stale_decisions: ['b'], inheritance: [], decision_history: [], declined: [],
      }),
    });
    renderPage(<DuplicatesPage />);
    // The list row says so too, in the shortest form the page uses.
    await screen.findByText('Identical bytes:g');
    expectWhole(byText('1 changed'), '1 changed');
    fireEvent.click(await screen.findByRole('button', { name: 'Review' }));
    const dialog = await screen.findByRole('dialog');
    await within(dialog).findByText('changed since reviewed');
    expectWhole(byText('changed since reviewed', dialog), 'changed since reviewed');
    expect(badges(dialog).filter((b) => visible(b) === 'changed since reviewed')).toHaveLength(1);
  });
});

describe('a degraded verdict', () => {
  const check = (name: string, state: string, summary: string) => ({ name, state, summary, detail: {} });

  it('shows "Degraded" whole, as the overall state and on the check that is degraded', async () => {
    mockFetch({
      [`${API}/system/status`]: () => json({
        state: 'degraded', version: '0.3.11', build_sha: null,
        checks: [check('database', 'ok', 'PostgreSQL is reachable.'), check('workers', 'degraded', 'One pool is slow to report.')],
      }),
      [`${API}/overview`]: () => json({ library: null }),
      [`${API}/version`]: () => json({ version: '0.3.11' }),
    });
    renderWithProviders(<SettingsPage />);
    await screen.findByText('One pool is slow to report.');

    const degraded = badges().filter((b) => visible(b).includes('Degraded'));
    expect(degraded, 'overall status and the degraded check, nothing else').toHaveLength(2);
    for (const badge of degraded) {
      expect(visible(badge)).toBe('! Degraded');
      expectWhole(badge, '! Degraded');
      // The accessible name does not substitute for the pixels (ADR-0028).
      expect(badge.getAttribute('aria-label')).toBe('Status: Degraded');
    }
    expect(badges().filter((b) => visible(b) === '✓ OK')).toHaveLength(1);
  });

  it('does not show Degraded for an unknown or failed check, which are different answers', async () => {
    mockFetch({
      [`${API}/system/status`]: () => json({
        state: 'failed', version: '0.3.11', build_sha: null,
        checks: [check('database', 'failed', 'PostgreSQL is not reachable.'), check('assets', 'unknown', 'Not measured.')],
      }),
      [`${API}/overview`]: () => json({ library: null }),
      [`${API}/version`]: () => json({ version: '0.3.11' }),
    });
    renderWithProviders(<SettingsPage />);
    await screen.findByText('Not measured.');
    expect(badges().some((b) => visible(b).includes('Degraded'))).toBe(false);
    expect(badges().map(visible)).toEqual(expect.arrayContaining(['✕ Failed', '? Unknown']));
  });
});
