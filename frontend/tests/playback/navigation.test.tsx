// @vitest-environment jsdom
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { App } from '../../src/App';
import { API, catalogueFile, fileDetail, json, appRoutes, installDomPolyfills, mockFetch, renderWithProviders } from '../support/app';
import { withMediaFake, type MediaFake } from '../support/media';

vi.mock('../../src/pages/OverviewPage', () => import('../support/harnessOverview'));

installDomPolyfills();
const fake = withMediaFake();

const EVENTS = ['play', 'playing', 'pause', 'emptied', 'loadstart', 'ended', 'error', 'seeking'];

async function mountAndPlay(f: MediaFake = fake) {
  mockFetch(appRoutes());
  renderWithProviders(<App />);
  await screen.findByRole('button', { name: 'Start flac-a' });
  const { element, control } = f.audio();
  fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
  act(() => {
    control.loadStart();
    control.loadMetadata(200);
    control.canPlay();
    control.tick(37);
  });
  return { element, control };
}

async function goTo(name: string) {
  // Mantine's NavLink renders an anchor with no href, so it has no role to query by.
  fireEvent.click(screen.getByText(name, { selector: '[class*="NavLink-label"]' }));
  await screen.findByRole('heading', { name: name === 'Duplicates' ? /Duplicate/ : name });
}

describe('the audio element across navigation (WORK-002 criteria 1 and 2)', () => {
  it('is one element, present from mount, with no controls, and the bar is absent until playback is requested', async () => {
    mockFetch(appRoutes());
    renderWithProviders(<App />);
    await screen.findByRole('button', { name: 'Start flac-a' });
    expect(document.querySelectorAll('audio')).toHaveLength(1);
    expect(document.querySelector('audio')?.hasAttribute('controls')).toBe(false);
    expect(screen.queryByRole('region', { name: 'Player' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: 'Start flac-a' }));
    expect(await screen.findByRole('region', { name: 'Player' })).toBeTruthy();
  });

  it('is the same DOM node after navigating Catalogue, Duplicates, Jobs and a file detail view, and was never interrupted', async () => {
    const { element, control } = await mountAndPlay();
    expect(screen.getByRole('region', { name: 'Player' }).querySelector('[data-status]')?.getAttribute('data-status')).toBe('playing');
    const src = element.getAttribute('src');

    // Anything a remount or restart would emit from here on is a failure.
    const seen: string[] = [];
    for (const type of EVENTS) element.addEventListener(type, () => seen.push(type));
    const loads = vi.spyOn(HTMLMediaElement.prototype, 'load');

    const steps: Array<[string, () => Promise<void>]> = [
      ['Catalogue', () => goTo('Catalogue')],
      ['file detail', async () => {
        fireEvent.click(await screen.findByText('Title f1'));
        await screen.findByRole('dialog');
      }],
      ['Duplicates', async () => {
        fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
        await goTo('Duplicates');
      }],
      ['Jobs', () => goTo('Jobs')],
    ];
    for (const [name, step] of steps) {
      await step();
      // Identity, not merely preserved state: a remounted element would be a
      // different node even if it were given the same src and position.
      const now = document.querySelector('audio');
      expect(now, `after ${name}`).toBe(element);
      expect(element.isConnected, `after ${name}`).toBe(true);
      expect(document.querySelectorAll('audio'), `after ${name}`).toHaveLength(1);
      expect(element.getAttribute('src'), `after ${name}`).toBe(src);
      expect(element.paused, `after ${name}`).toBe(false);
      expect(element.currentTime, `after ${name}`).toBe(37);
    }
    expect(seen).toEqual([]);
    expect(loads).not.toHaveBeenCalled();
    expect(control.element).toBe(element);

    await goTo('Catalogue');
    expect(within(screen.getByRole('region', { name: 'Player' })).getByText('Playing')).toBeTruthy();
  });

  it('would notice a player placed inside the page switch (the failure this criterion exists for)', async () => {
    // A control experiment: the same identity assertion against the wrong
    // structure. If this did not fail, the real assertion above proves nothing.
    const { useState } = await import('react');
    function Wrong() {
      const [page, setPage] = useState('a');
      return (
        <div>
          <button type="button" onClick={() => setPage(page === 'a' ? 'b' : 'a')}>
            switch
          </button>
          {page === 'a' && <audio data-testid="a" />}
          {page === 'b' && <audio data-testid="b" />}
        </div>
      );
    }
    renderWithProviders(<Wrong />);
    const before = document.querySelector('audio');
    fireEvent.click(screen.getByRole('button', { name: 'switch' }));
    expect(document.querySelector('audio')).not.toBe(before);
    expect(before?.isConnected).toBe(false);
  });

  it('leaves playback and position untouched when a catalogue filter or page changes', async () => {
    const { element } = await mountAndPlay();
    await goTo('Catalogue');
    const seen: string[] = [];
    for (const type of EVENTS) element.addEventListener(type, () => seen.push(type));
    await screen.findByText('Title f1');

    fireEvent.change(screen.getByLabelText('Search'), { target: { value: 'artist' } });
    await waitFor(() => expect(screen.getByLabelText('Search')).toHaveProperty('value', 'artist'));
    fireEvent.click(await screen.findByRole('button', { name: '2' }));
    await screen.findByText('Title f1');

    expect(document.querySelector('audio')).toBe(element);
    expect(element.paused).toBe(false);
    expect(element.currentTime).toBe(37);
    expect(seen).toEqual([]);
    expect(screen.getByRole('region', { name: 'Player' }).querySelector('[data-status]')?.getAttribute('data-status')).toBe('playing');
  });

  it('leaves playback and position untouched when a different duplicate group is selected', async () => {
    const { element } = await mountAndPlay();
    await goTo('Duplicates');
    const seen: string[] = [];
    for (const type of EVENTS) element.addEventListener(type, () => seen.push(type));

    const reviews = await screen.findAllByRole('button', { name: 'Review' });
    fireEvent.click(reviews[0] as HTMLElement);
    await screen.findByRole('dialog');
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    fireEvent.click((await screen.findAllByRole('button', { name: 'Review' }))[1] as HTMLElement);
    await screen.findByRole('dialog');

    expect(document.querySelector('audio')).toBe(element);
    expect(element.paused).toBe(false);
    expect(element.currentTime).toBe(37);
    expect(seen).toEqual([]);
  });
});

it('keeps same-title catalogue rows independent and never opens a drawer on play or append', async () => {
  const files = ['one', 'two', 'missing'].map(id =>
    catalogueFile(id, { title: 'Twin', playable: id !== 'missing', revision_id: id + '-rev' }));
  mockFetch(appRoutes({
    [`${API}/catalogue/files`]: r => r.url.split('?')[0] === `${API}/catalogue/files`
      ? json({ total: 3, page: 1, page_size: 50, pages: 1, files })
      : json(fileDetail('one')),
  }));
  renderWithProviders(<App />);
  await screen.findByRole('button', { name: 'Start flac-a' });
  await goTo('Catalogue');
  const buttons = await screen.findAllByRole('button', { name: 'Play Twin' });
  expect(buttons).toHaveLength(2);
  fireEvent.click(buttons[0] as HTMLElement);
  expect(buttons[0]?.getAttribute('aria-current')).toBe('true');
  expect(buttons[1]?.getAttribute('aria-current')).toBe('false');
  fireEvent.click(screen.getAllByRole('button', { name: 'Add Twin to queue' })[1] as HTMLElement);
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(screen.getByRole('button', { name: 'Queue (1)' })).toBeTruthy();
  expect(fake.audio().element.src).toContain('/one/audio?revision=one-rev');
});

it('auditions a candidate without making a review decision or exposing a stale side', async () => {
  const side = { title:'Title x', path:'x.flac', container:'flac', audio_codec:'flac', file_id:'x', revision_id:'rev', playable:true };
  const { requests } = mockFetch(appRoutes({
    [`${API}/duplicates/pairs`]: () => json({total:1, pages:1, pairs:[{
      id:'edge', meaning:{}, evidence:{}, score:null, decision:null, a:side,
      b:{...side, file_id:'y',revision_id:'old',playable:false}
    }]}),
  }));
  renderWithProviders(<App />);
  await screen.findByRole('button', { name: 'Start flac-a' });
  await goTo('Duplicates');
  fireEvent.click(screen.getByText(/^Candidates/));
  fireEvent.click(await screen.findByRole('button', { name: 'Play Title x' }));
  expect(fake.audio().element.src).toContain('/x/audio?revision=rev');
  expect(requests.some(r => r.method === 'POST')).toBe(false);
});
