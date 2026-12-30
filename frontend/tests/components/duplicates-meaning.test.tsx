// @vitest-environment jsdom
//
// Two things on the Duplicates page that carry meaning rather than layout, and
// that were verified in a browser once and never guarded: a score is labelled by
// the method that produced it (a tag match is not "audio similarity"), and a
// refusal says what caused it.
import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { DuplicatesPage } from '../../src/pages/DuplicatesPage';
import { API, groupRow, installDomPolyfills, json, mockFetch, type RouteHandler } from '../support/app';
import { renderPage } from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
withMediaFake();
beforeEach(() => localStorage.clear());

const side = (id: string) => ({
  file_id: id, revision_id: `r-${id}`, path: `${id}.mp3`, title: id, playable: false, duration_seconds: 100,
  container: 'mp3', audio_codec: 'mp3',
});
const pair = (id: string, method: string, score: number | null) => ({
  id, classification: 'probable_recording', method, meaning: { label: 'Same recording' },
  score, evidence: {}, a: side(`${id}a`), b: side(`${id}b`), decision: null, review_group_key: `k-${id}`,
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

describe('what a pair score is called', () => {
  it('calls a tag match a tag match and an acoustic score audio similarity, never the other way round', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 0, page: 1, page_size: 25, pages: 1, groups: [] }),
      [`${API}/duplicates/pairs`]: () => json({
        total: 2, page: 1, page_size: 25, pages: 1,
        pairs: [pair('text', 'text', 0.855), pair('audio', 'fingerprint', 0.931)],
      }),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('radio', { name: /^Candidates/ }));

    expect(await screen.findByText(/tags match 85\.5%/)).toBeTruthy();
    expect(screen.getByText(/audio similarity 93\.1%/)).toBeTruthy();
    // Exactly one of each: the text score is not described as acoustic, nor the reverse.
    expect(screen.getAllByText(/^audio similarity \d/)).toHaveLength(1);
    expect(screen.getAllByText(/^tags match \d/)).toHaveLength(1);
  });

  it('shows no score at all for a pair that has none', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 0, page: 1, page_size: 25, pages: 1, groups: [] }),
      [`${API}/duplicates/pairs`]: () => json({
        total: 1, page: 1, page_size: 25, pages: 1, pairs: [pair('none', 'fingerprint', null)],
      }),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('radio', { name: /^Candidates/ }));
    await screen.findAllByText('Same recording');
    expect(screen.queryByText(/^audio similarity \d/)).toBeNull();
    expect(screen.queryByText(/^tags match \d/)).toBeNull();
  });
});

describe('a refused decision', () => {
  const member = (id: string) => ({
    playable: false, file_id: id, revision_id: `${id}-rev`, path: `Music/${id}.flac`, size_bytes: 1000,
    sha256: id, parse_status: 'ok', valid: true, container: 'flac', audio_codec: 'flac', lossless: true,
    bit_depth: 16, bitrate_bps: null, bitrate_source: null, sample_rate_hz: 44100, channels: 2,
    duration_seconds: 200, tags: {}, artwork: [], evidence: [], disposition: null, decision_is_stale: false,
  });

  it('says nothing was changed and names each group that would have been left with no keeper', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 1, page: 1, page_size: 25, pages: 1, groups: [{ ...groupRow('bytes:g'), stale_decisions: 0, needs_review: true, decided_members: 0 }] }),
      [`${API}/duplicates/group/decisions`]: () => json({
        code: 'refused', message: 'That would leave a group with no keeper.',
        details: { conflicts: [
          { group_key: 'bytes:g', reason: 'every copy would be unwanted', members: 2 },
          { group_key: 'text:other', reason: 'shares a file with bytes:g', members: 3 },
        ] },
      }, 409),
      [`${API}/duplicates/group`]: () => json({
        group_key: 'bytes:g', relation: 'bytes', meaning: { label: 'Identical files' }, member_count: 2,
        members: [member('a'), member('b')], recommendation: null, stale_decisions: [], inheritance: [], decision_history: [], declined: [],
      }),
    });
    renderPage(<DuplicatesPage />);
    await screen.findByText('Identical bytes:g');
    fireEvent.click(await screen.findByRole('button', { name: 'Review' }));
    const dialog = await screen.findByRole('dialog');
    fireEvent.click(await within(dialog).findByRole('button', { name: /^Keep all/ }));
    fireEvent.click(within(dialog).getByRole('button', { name: 'Save decisions' }));

    const alert = (await within(dialog).findByText('Nothing was changed')).closest('[role="alert"]') as HTMLElement;
    expect(alert.textContent).toContain('That would leave a group with no keeper.');
    expect(alert.textContent).toContain('every copy would be unwanted');
    expect(alert.textContent).toContain('text:other');
    expect(alert.textContent).toContain('shares a file with bytes:g');
  });
});

describe('starting an analysis', () => {
  it('shows why the server refused to start one', async () => {
    duplicatesRoutes({
      [`${API}/duplicates/groups`]: () => json({ total: 0, page: 1, page_size: 25, pages: 1, groups: [] }),
      [`${API}/analysis/runs`]: () => json({ detail: 'A scan is already running on this library.' }, 409),
    });
    renderPage(<DuplicatesPage />);
    fireEvent.click(await screen.findByRole('button', { name: 'Check for duplicates' }));

    expect(await screen.findByText('A scan is already running on this library.')).toBeTruthy();
  });
});
