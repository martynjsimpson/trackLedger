// @vitest-environment jsdom
//
// WORK-035: each filter row has a "Reset filters" control. Four rows are
// covered across two files: the catalogue, the duplicate groups and the
// duplicate pairs here, and the jobs page (three panes) in jobs-table.test.tsx.
//
// What a reset must do is asserted on what the user sees, not only on what is
// sent: a controlled Select left showing a stale choice while the query is
// unfiltered is a table that misreports itself, and a request-only assertion
// cannot see it.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it } from 'vitest';
import { CataloguePage } from '../../src/pages/CataloguePage';
import { DuplicatesPage } from '../../src/pages/DuplicatesPage';
import { API, groupRow, installDomPolyfills, json, mockFetch } from '../support/app';
import { choose, mockCatalogue, playableFile, renderPage, settled, type CatalogueNet } from '../support/catalogue';
import { withMediaFake } from '../support/media';

installDomPolyfills();
withMediaFake();
beforeEach(() => localStorage.clear());

const reset = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Reset filters' });
const value = (name: string) => screen.getByRole<HTMLInputElement>('combobox', { name }).value;
const activePage = () =>
  screen.getAllByRole('button').find((b) => b.getAttribute('data-active') === 'true')?.textContent;

describe('catalogue: Reset filters', () => {
  let net: CatalogueNet;
  async function mount() {
    net = mockCatalogue([playableFile('f1'), playableFile('f2')], {
      extra: {
        [`${API}/catalogue/browse`]: () =>
          json({ total: 1, page: 1, page_size: 50, pages: 1, groups: [{ value: 'An Artist', label: 'An Artist', files: 2 }] }),
      },
    });
    renderPage(<CataloguePage />);
    await screen.findByText('Title f1');
  }

  it('is disabled and inert while nothing is filtered', async () => {
    await mount();
    expect(reset().disabled).toBe(true);
    const before = net.requests.length;
    fireEvent.click(reset());
    expect(net.requests.length).toBe(before);
  });

  it.each([
    ['Filter', 'Missing artist', 'All files'],
    ['Format', 'FLAC', 'Any format'],
    ['Codec', 'ALAC (lossless)', 'Any codec'],
  ])('%s: choosing "%s" enables the reset, and the reset makes the select display "%s"', async (label, option, unfiltered) => {
    await mount();
    await settled(net, () => choose(label, option));
    expect(value(label)).toBe(option);
    expect(reset().disabled).toBe(false);

    fireEvent.click(reset());

    expect(value(label)).toBe(unfiltered);
    expect(reset().disabled).toBe(true);
  });

  it('clears the search text, the three selects and the page together, and shows the unfiltered list', async () => {
    await mount();
    fireEvent.change(screen.getByRole('textbox', { name: 'Search' }), { target: { value: 'abc' } });
    await settled(net, () => choose('Filter', 'No tags at all'));
    await settled(net, () => choose('Format', 'MP3'));
    await settled(net, () => choose('Codec', 'MP3'));
    await settled(net, () => fireEvent.click(screen.getByRole('button', { name: '2' })));
    expect(net.last().get('page')).toBe('2');
    expect(activePage()).toBe('2');

    fireEvent.click(reset());

    expect(screen.getByRole<HTMLInputElement>('textbox', { name: 'Search' }).value).toBe('');
    expect([value('Filter'), value('Format'), value('Codec')]).toEqual(['All files', 'Any format', 'Any codec']);
    await waitFor(() => expect(activePage()).toBe('1'));
    await screen.findByText('Title f1');
    expect(reset().disabled).toBe(true);
  });

  it('keeps the sort the user chose', async () => {
    await mount();
    await settled(net, () => fireEvent.click(screen.getByRole('button', { name: 'Artist' })));
    fireEvent.change(screen.getByRole('textbox', { name: 'Search' }), { target: { value: 'abc' } });
    await screen.findByRole('table');
    fireEvent.click(reset());
    await screen.findByRole('table');
    expect(value('Sort by')).toBe('Artist');
    expect(screen.getByRole('columnheader', { name: 'Artist' }).getAttribute('aria-sort')).toBe('descending');
    expect(screen.getByRole('button', { name: 'Sort ascending' }).textContent).toBe('Descending');
  });

  it('keeps a frozen cross-page selection, with its count and the scope it was frozen with', async () => {
    await mount();
    await settled(net, () => choose('Filter', 'Missing artist'));
    fireEvent.click(screen.getByRole('button', { name: 'Select all matching' }));
    const alert = await screen.findByText(/123 files selected across all pages/);
    expect(JSON.parse(net.selections()[0]?.body ?? '{}')).toMatchObject({ issue: 'missing_artist' });

    fireEvent.click(reset());

    expect(value('Filter')).toBe('All files');
    expect(screen.getByText(/123 files selected across all pages/)).toBe(alert);
    // Nothing re-ran the selection: it is a fixed list, not a filter.
    expect(net.selections()).toHaveLength(1);
  });

  it('clears an artist or album drill-down, which is a filter too', async () => {
    await mount();
    fireEvent.click(screen.getByRole('radio', { name: 'Artists' }));
    fireEvent.click(await screen.findByText('An Artist'));
    await screen.findByText('Showing artist');
    expect(reset().disabled).toBe(false);

    fireEvent.click(reset());

    await waitFor(() => expect(screen.queryByText('Showing artist')).toBeNull());
    expect(reset().disabled).toBe(true);
  });

  it('in the Artists view, Filter, Format and Codec are disabled but still hold their values, and the reset still works', async () => {
    await mount();
    await settled(net, () => choose('Format', 'FLAC'));
    fireEvent.click(screen.getByRole('radio', { name: 'Artists' }));
    await screen.findByText('An Artist');
    for (const name of ['Filter', 'Format', 'Codec']) {
      expect(screen.getByRole<HTMLInputElement>('combobox', { name }).disabled).toBe(true);
    }
    expect(value('Format')).toBe('FLAC');
    expect(reset().disabled).toBe(false);

    fireEvent.click(reset());

    expect(value('Format')).toBe('Any format');
    expect(reset().disabled).toBe(true);
    // The view is not a filter.
    expect(screen.getByRole('radio', { name: 'Artists' })).toHaveProperty('checked', true);
  });
});

describe('duplicates: Reset filters', () => {
  function mountDuplicates() {
    const pairs: unknown[] = [];
    const net = mockFetch({
      [`${API}/duplicates/summary`]: () => json({
        groups: { total: 0, by_relation: {}, reviewed: 0, awaiting_review: 0 },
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
      [`${API}/duplicates/groups`]: ({ url }) => {
        const page = Number(new URL(url, 'http://x').searchParams.get('page') ?? '1');
        return json({ total: 60, page, page_size: 25, pages: 3, groups: [groupRow(`bytes:p${String(page)}`)] });
      },
      [`${API}/duplicates/pairs`]: () => json({ total: 0, page: 1, page_size: 25, pages: 1, pairs }),
      [`${API}/duplicates/recording-rules`]: () => json({ audio: true, tags: true, similarity: 0.9, coverage: 0.9, duration: 5, leading: 1, trailing: 1 }),
    });
    const { client } = renderPage(<DuplicatesPage />);
    // The query the page is observing now. Not the last request: a reset lands
    // on the cached unfiltered query and asks the server nothing.
    const shown = (key: string) =>
      client.getQueryCache().findAll({ queryKey: [key] }).find((q) => q.getObserversCount() > 0)?.queryKey.slice(1);
    const queries = (path: string) =>
      net.requests.filter((r) => r.url.split('?')[0] === `${API}/duplicates/${path}`).map((r) => new URL(r.url, 'http://x').searchParams);
    return { net, queries, shown };
  }

  describe('groups', () => {
    it('is disabled while nothing is filtered, and each of the three filters enables it and is shown unfiltered after', async () => {
      mountDuplicates();
      await screen.findByText('Identical bytes:p1');
      expect(reset().disabled).toBe(true);
      for (const [label, option, unfiltered] of [
        ['Evidence', 'Identical files', 'All proven equality'],
        ['Review state', 'Reviewed', 'Any'],
        ['Suggestion', 'No valid copy', 'Any suggestion'],
      ] as const) {
        fireEvent.click(screen.getByRole('combobox', { name: label }));
        fireEvent.click(within(await screen.findByRole('listbox', { name: label, hidden: true })).getByRole('option', { name: option, hidden: true }));
        expect(value(label)).toBe(option);
        expect(reset().disabled).toBe(false);
        fireEvent.click(reset());
        expect(value(label)).toBe(unfiltered);
        expect(reset().disabled).toBe(true);
      }
    });

    it('clears all three together and returns to page 1 from a later page', async () => {
      const { shown } = mountDuplicates();
      await screen.findByText('Identical bytes:p1');
      for (const [label, option] of [['Evidence', 'Identical audio'], ['Review state', 'Not yet reviewed']] as const) {
        fireEvent.click(screen.getByRole('combobox', { name: label }));
        fireEvent.click(within(await screen.findByRole('listbox', { name: label, hidden: true })).getByRole('option', { name: option, hidden: true }));
      }
      fireEvent.click(await screen.findByRole('button', { name: '2' }));
      await screen.findByText('Identical bytes:p2');
      expect(shown('duplicate-groups')).toEqual(['payload', 'undecided', '', 2]);
      expect(activePage()).toBe('2');

      fireEvent.click(reset());

      expect([value('Evidence'), value('Review state'), value('Suggestion')]).toEqual(['All proven equality', 'Any', 'Any suggestion']);
      await screen.findByText('Identical bytes:p1');
      expect(activePage()).toBe('1');
      expect(shown('duplicate-groups')).toEqual(['', '', '', 1]);
    });
  });

  describe('pairs', () => {
    async function openCandidates() {
      const ctx = mountDuplicates();
      await screen.findByText('Identical bytes:p1');
      fireEvent.click(screen.getByRole('radio', { name: /^Candidates/ }));
      await screen.findByRole('combobox', { name: 'Your verdict' });
      return ctx;
    }
    const pick = async (label: string, option: string) => {
      fireEvent.click(screen.getByRole('combobox', { name: label }));
      fireEvent.click(within(await screen.findByRole('listbox', { name: label, hidden: true })).getByRole('option', { name: option, hidden: true }));
    };

    it('starts ENABLED, because the page opens on "Needs review", which is a filter, and "unfiltered" is Any', async () => {
      await openCandidates();
      expect(value('Your verdict')).toBe('Needs review');
      expect(reset().disabled).toBe(false);
    });

    it('returns both selects to unfiltered, shows it, asks for no verdict filter, and then disables itself', async () => {
      const { queries } = await openCandidates();
      await pick('What the evidence suggests', 'Related');
      await pick('Your verdict', 'Judged different');
      await waitFor(() => expect(queries('pairs').at(-1)?.get('decision')).toBe('distinct'));
      expect(queries('pairs').at(-1)?.get('classification')).toBe('related_candidate');

      fireEvent.click(reset());

      expect(value('What the evidence suggests')).toBe('All candidates');
      expect(value('Your verdict')).toBe('Any');
      await waitFor(() => expect(reset().disabled).toBe(true));
      await waitFor(() => {
        const sent = queries('pairs').at(-1);
        expect(sent?.has('decision')).toBe(false);
        expect(sent?.has('classification')).toBe(false);
      });
    });

    it('can be reset from "Any" back to nothing filtered only by choosing, and is disabled at Any', async () => {
      await openCandidates();
      await pick('Your verdict', 'Any');
      expect(reset().disabled).toBe(true);
      await pick('Your verdict', 'Automatically matched');
      expect(reset().disabled).toBe(false);
    });
  });
});
