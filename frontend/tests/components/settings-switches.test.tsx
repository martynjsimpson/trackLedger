// @vitest-environment jsdom
//
// The on/off switches on Settings: the online services and credit tidying, and
// the ways into them from the Metadata page, which no longer has its own.
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { App } from '../../src/App';
import type { CreditFormat, MetadataSummary } from '../../src/api';
import { MetadataPage } from '../../src/pages/MetadataPage';
import { SettingsPage } from '../../src/pages/SettingsPage';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, appRoutes, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

type Change = {
  provider?: Partial<MetadataSummary['provider']>;
  sound?: Partial<MetadataSummary['sound']>;
  covers?: Partial<MetadataSummary['covers']>;
  counts?: Partial<MetadataSummary['counts']>;
};

/** MusicBrainz and the covers off, AcoustID configured and off, unless changed. */
function summary(change: Change = {}): MetadataSummary {
  return {
    provider: {
      key: 'musicbrainz', name: 'MusicBrainz', enabled: false, changed_at: null, ...change.provider,
    },
    sound: {
      key: 'acoustid', name: 'AcoustID', enabled: false, changed_at: null, configured: true,
      missing: [], refused: null, ...change.sound,
    },
    covers: {
      key: 'coverartarchive', name: 'Cover Art Archive', enabled: false, changed_at: null,
      refused: null, ...change.covers,
    },
    counts: {
      matched: 0, ambiguous: 0, unmatched: 0, accepted: 0, none_right: 0, needs_another_look: 0,
      out_of_date: 0, not_looked_up: 0, ...change.counts,
    },
    lookup: null,
  };
}

const unset: Partial<MetadataSummary['sound']> = {
  configured: false,
  missing: ['TRACKLEDGER_ACOUSTID_APP_KEY', 'TRACKLEDGER_ACOUSTID_USER_KEY'],
};

const tidyingOff: CreditFormat = { mode: 'keep', version: 1, approvals_resting: 0 };

function routes(
  state: MetadataSummary,
  extra: Record<string, RouteHandler> = {},
): ReturnType<typeof mockFetch> {
  return mockFetch(
    appRoutes({
      [`${API}/metadata/summary`]: () => json(state),
      [`${API}/metadata/credit-format`]: () => json(tidyingOff),
      [`${API}/system/status`]: () =>
        json({ state: 'ok', version: '1.0.0', build_sha: null, checks: [] }),
      [`${API}/catalogue/overview`]: () => json({ library: null }),
      [`${API}/version`]: () => json({ version: '1.0.0', build_sha: null }),
      ...extra,
    }),
  );
}

const group = (name: string) => screen.findByRole('group', { name });
const switchIn = (card: HTMLElement, name: string | RegExp) =>
  within(card).getByRole<HTMLInputElement>('switch', { name });
const puts = (net: ReturnType<typeof mockFetch>) =>
  net.requests.filter((r) => r.method === 'PUT').map((r) => [r.url.replace(API, ''), r.body]);

describe('online service switches', () => {
  it.each([
    ['MusicBrainz', 'provider', 'musicbrainz', false],
    ['AcoustID', 'sound', 'acoustid', true],
    ['Cover Art Archive', 'covers', 'coverartarchive', false],
  ] as const)('stores a change to %s and shows what is stored', async (name, part, key, was) => {
    const state = summary({ [part]: { enabled: was } });
    const net = routes(state, {
      [`${API}/metadata/providers/${key}`]: () => {
        state[part].enabled = !was;
        return json(state[part]);
      },
    });
    renderWithProviders(<SettingsPage />);

    const card = await group(name);
    expect(switchIn(card, name).checked).toBe(was);
    expect(within(card).getByText(was ? 'On' : 'Off')).toBeTruthy();
    fireEvent.click(switchIn(card, name));

    expect(await within(card).findByText(was ? 'Off' : 'On')).toBeTruthy();
    expect(switchIn(card, name).checked).toBe(!was);
    expect(puts(net)).toEqual([[`/metadata/providers/${key}`, `{"enabled":${!was}}`]]);
  });

  it.each([
    ['MusicBrainz', [
      /Sent to musicbrainz\.org: artist, title and approximate duration/,
      /Never sent: your audio, file names, folders/,
      /Nothing is sent until you start a lookup\..*What was found is kept\./,
    ]],
    ['AcoustID', [
      /Sent to acoustid\.org: a fingerprint of the sound, the track's length and your two keys\./,
      /Never sent: your audio, tags, file names or folders\./,
      /Lookups are tied to your AcoustID account\./,
    ]],
    ['Cover Art Archive', [
      /sends the release's MusicBrainz ID and TrackLedger's name, version and project address/i,
      /Nothing about your files is sent\./,
      /Covers remain the copyright of their owners\./,
    ]],
  ])('says what %s is sent while it is still off', async (name, texts) => {
    routes(summary());
    renderWithProviders(<SettingsPage />);

    const card = await group(name);
    expect(switchIn(card, name).checked).toBe(false);
    for (const text of texts) expect(card.textContent).toMatch(text);
  });

  it('will not turn AcoustID on without its keys, and names them', async () => {
    routes(summary({ sound: unset }));
    renderWithProviders(<SettingsPage />);

    const card = await group('AcoustID');
    expect(switchIn(card, 'AcoustID').disabled).toBe(true);
    expect(within(card).getByText('Not set up')).toBeTruthy();
    expect(card.textContent).toContain('TRACKLEDGER_ACOUSTID_APP_KEY and TRACKLEDGER_ACOUSTID_USER_KEY');
  });

  it('can still turn AcoustID off after its keys have gone', async () => {
    const state = summary({ sound: { ...unset, enabled: true } });
    const net = routes(state, {
      [`${API}/metadata/providers/acoustid`]: () => {
        state.sound.enabled = false;
        return json(state.sound);
      },
    });
    renderWithProviders(<SettingsPage />);

    const card = await group('AcoustID');
    expect(within(card).getByText('On, but not set up')).toBeTruthy();
    fireEvent.click(switchIn(card, 'AcoustID'));

    expect(await within(card).findByText('Not set up')).toBeTruthy();
    expect(switchIn(card, 'AcoustID').disabled).toBe(true);
    expect(puts(net)).toEqual([['/metadata/providers/acoustid', '{"enabled":false}']]);
  });

  it.each([
    [true, false, 1],
    [true, true, 0],
    [false, false, 0],
  ])('says AcoustID waits for MusicBrainz: on %s, MusicBrainz on %s', async (sound, mb, shown) => {
    routes(summary({ sound: { enabled: sound }, provider: { enabled: mb } }));
    renderWithProviders(<SettingsPage />);

    const card = await group('AcoustID');
    expect(within(card).queryAllByText('AcoustID is used only while MusicBrainz is on.'))
      .toHaveLength(shown);
  });

  // The handler stores the change and then fails, so only a reload after the
  // failure can show the stored value.
  it('shows the error and then the stored value when a change fails', async () => {
    const state = summary();
    routes(state, {
      [`${API}/metadata/providers/musicbrainz`]: () => {
        state.provider.enabled = true;
        return json({ code: 'http_503', message: 'The database is down.' }, 503);
      },
    });
    renderWithProviders(<SettingsPage />);

    const card = await group('MusicBrainz');
    fireEvent.click(switchIn(card, 'MusicBrainz'));

    expect(await within(card).findByText('The database is down.')).toBeTruthy();
    await waitFor(() => expect(switchIn(card, 'MusicBrainz').checked).toBe(true));
  });
});

const refusedAt = '2026-12-28T09:00:00Z';

it.each([
  [
    'AcoustID',
    { sound: { enabled: true, refused: { at: refusedAt, because: 'user_key' as const } } },
    /AcoustID refused the user key on .*MusicBrainz lookups still work\./,
  ],
  [
    'the Cover Art Archive',
    { covers: { enabled: true, refused: { at: refusedAt, because: 'access' as const } } },
    /The Cover Art Archive refused the request on /,
  ],
])('shows a refusal by %s on Settings and on Metadata', async (_, change, words) => {
  routes(summary({ provider: { enabled: true }, ...change }));
  const settings = renderWithProviders(<SettingsPage />);
  expect(await screen.findByText(words)).toBeTruthy();
  settings.unmount();

  renderWithProviders(<PlaybackProvider><MetadataPage /></PlaybackProvider>);
  expect(await screen.findByText(words)).toBeTruthy();
});

describe('credit tidying', () => {
  it('turns on, says so and offers the way to Proposals', async () => {
    let format = tidyingOff;
    const net = routes(summary(), {
      [`${API}/metadata/credit-format`]: ({ method }) => {
        if (method === 'PUT') format = { ...format, mode: 'feat_in_title', version: 2 };
        return json(format);
      },
    });
    const onOpenProposals = vi.fn();
    renderWithProviders(<SettingsPage onOpenProposals={onOpenProposals} />);

    const card = await group('Credit tidying');
    expect(within(card).getByText('Off')).toBeTruthy();
    fireEvent.click(switchIn(card, /featured artists/));

    expect(await within(card).findByText('On')).toBeTruthy();
    expect(puts(net)).toEqual([
      ['/metadata/credit-format', '{"mode":"feat_in_title","expected_version":1}'],
    ]);
    fireEvent.click(within(card).getByRole('button', { name: 'Go to Proposals' }));
    expect(onOpenProposals).toHaveBeenCalledOnce();
  });

  it('says how many approvals stop counting before switching tidying off', async () => {
    const format: CreditFormat = { mode: 'feat_in_title', version: 4, approvals_resting: 3 };
    const net = routes(summary(), {
      [`${API}/metadata/credit-format`]: ({ method }) =>
        method === 'PUT'
          ? json({ code: 'credit_format_changed', message: 'This setting has changed.' }, 409)
          : json(format),
    });
    renderWithProviders(<SettingsPage />);
    const toggle = () => screen.findByRole<HTMLInputElement>('switch', { name: /featured artists/ });

    fireEvent.click(await toggle());
    expect(screen.getByText('3 approvals of these changes will stop counting.')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(puts(net)).toEqual([]);

    fireEvent.click(await toggle());
    fireEvent.click(await screen.findByRole('button', { name: 'Turn off' }));

    expect(await screen.findByText('This setting has changed.')).toBeTruthy();
    expect(puts(net).map(([, body]) => body)).toEqual(['{"mode":"keep","expected_version":4}']);
    expect((await toggle()).checked).toBe(true);
    expect(screen.queryByText('Simulate to update the proposals.')).toBeNull();
  });
});

describe('the Metadata page', () => {
  function metadata(change: Change) {
    const onOpenSettings = vi.fn();
    routes(summary(change));
    renderWithProviders(
      <PlaybackProvider><MetadataPage onOpenSettings={onOpenSettings} /></PlaybackProvider>,
    );
    return onOpenSettings;
  }

  it.each([
    ['nothing is on or set up', { sound: unset }, [
      'MusicBrainz is off.', 'AcoustID is not set up.', 'Cover Art Archive is off.',
    ]],
    ['only AcoustID is off', { provider: { enabled: true }, covers: { enabled: true } }, [
      'AcoustID is off.',
    ]],
  ])('has no switches and points to Settings when %s', async (_, change, lines) => {
    const onOpenSettings = metadata(change);

    const buttons = await screen.findAllByRole('button', { name: /^Open Settings for / });
    expect(buttons.map((button) => button.parentElement?.textContent))
      .toEqual(lines.map((line) => `${line}Open Settings`));
    expect(screen.queryByRole('switch')).toBeNull();
    expect(screen.queryByRole('button', { name: /^Turn (on|off) / })).toBeNull();

    fireEvent.click(buttons[0] as HTMLElement);
    expect(onOpenSettings).toHaveBeenCalledWith('online-services');
  });

  it.each(['Problems', 'Rules'])('links from %s to credit tidying', async (tab) => {
    const onOpenSettings = metadata({ counts: { ambiguous: 1 } });

    fireEvent.click(await screen.findByRole('tab', { name: tab }));
    fireEvent.click(await screen.findByRole('button', { name: 'Credit tidying on Settings' }));

    expect(onOpenSettings).toHaveBeenCalledWith('credit-tidying');
  });
});

it.each([
  ['Open Settings for MusicBrainz', 'MusicBrainz'],
  ['Credit tidying on Settings', 'Credit tidying'],
])('arrives at the linked part of Settings from "%s"', async (link, part) => {
  const scrolled: Element[] = [];
  window.HTMLElement.prototype.scrollIntoView = function (this: Element) {
    scrolled.push(this);
  };
  routes(summary());
  renderWithProviders(<App />);
  fireEvent.click(await screen.findByText('Metadata', { selector: '[class*="NavLink-label"]' }));
  // The Problems tab is what an untouched library opens on.
  fireEvent.click(await screen.findByRole('button', { name: link }));

  const card = await group(part);
  await waitFor(() => expect(scrolled.some((element) => element.contains(card))).toBe(true));
});
