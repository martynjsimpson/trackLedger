// @vitest-environment jsdom
//
// A refused keeper choice names the files and which to keep, and can be put
// right where it is shown (ADR-0031).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { expect, it } from 'vitest';

import { GroupDetailDrawer } from '../../src/components/GroupDetailDrawer';
import { PlaybackProvider } from '../../src/playback/PlaybackProvider';
import {
  API, installDomPolyfills, json, mockFetch, renderWithProviders,
} from '../support/app';

installDomPolyfills();

const member = (id: string, disposition: string | null = null) => ({
  playable: false, file_id: id, revision_id: `${id}-rev`, path: `Music/${id}.flac`, size_bytes: 1000,
  sha256: id, parse_status: 'ok', valid: true, container: 'flac', audio_codec: 'flac', lossless: true,
  bit_depth: 16, bitrate_bps: null, bitrate_source: null, sample_rate_hz: 44100, channels: 2,
  duration_seconds: 200, tags: {}, artwork: [], evidence: [], disposition, decision_is_stale: false,
});

const group = (key: string, members: ReturnType<typeof member>[], settledBy: string | null = null) => ({
  group_key: key, relation: 'bytes', meaning: { label: 'Identical files' }, member_count: members.length,
  members, recommendation: null, stale_decisions: [], settled_by: settledBy, inheritance: [],
  declined: [], decision_history: [],
});

/** The groups by key, and what saving decisions answers. */
function mount(
  groups: ReturnType<typeof group>[],
  save: () => Response = () => json({ recorded: 1 }),
) {
  const net = mockFetch({
    [`${API}/duplicates/group/decisions`]: save,
    [`${API}/duplicates/group`]: (request) => {
      const key = new URL(request.url, 'http://x').searchParams.get('key');
      return json(groups.find((found) => found.group_key === key));
    },
  });
  renderWithProviders(
    <PlaybackProvider>
      <GroupDetailDrawer groupKey="bytes:g" onClose={() => undefined} />
    </PlaybackProvider>,
  );
  return net;
}

const refusal = (groupKey: string, keep: { file_id: string; path: string }) => () =>
  json(
    {
      code: 'refused',
      message: `Keep ${keep.path}, or no copy of this audio would be left.`,
      details: {
        conflicts: [{
          group_key: groupKey, reason: 'would leave no copy',
          files: [{ file_id: 'a', path: 'Music/a.flac' }, { file_id: 'b', path: 'Music/b.flac' }],
          keep,
        }],
      },
    },
    409,
  );

const radio = (path: string, label: string) => {
  const row = screen.getByText(path, { selector: 'td p' }).closest('tr') as HTMLElement;
  return within(row).getByRole<HTMLInputElement>('radio', { name: label });
};

it('names the files and the copy to keep, and saves the changed choice', async () => {
  let refused = true;
  const net = mount([group('bytes:g', [member('a', 'unwanted'), member('b', 'unwanted')])], () => {
    if (!refused) return json({ recorded: 2 });
    refused = false;
    return refusal('bytes:g', { file_id: 'a', path: 'Music/a.flac' })();
  });
  const save = await screen.findByRole('button', { name: 'Save decisions' });
  fireEvent.click(save);

  const alert = (await screen.findByText('Nothing was changed')).closest('[role="alert"]') as HTMLElement;
  expect(within(alert).getByText('Music/b.flac')).toBeTruthy();
  expect(within(alert).getByText('Keep this one: Music/a.flac')).toBeTruthy();
  fireEvent.click(within(alert).getByRole('button', { name: 'Keep that copy' }));
  expect(radio('Music/a.flac', 'Keeper').checked).toBe(true);
  fireEvent.click(save);

  await waitFor(() => expect(net.requests.filter((r) => r.method === 'POST')).toHaveLength(2));
  const sent = net.requests.filter((r) => r.method === 'POST')[1];
  expect(JSON.parse(sent?.body ?? '{}')).toMatchObject({
    decisions: [{ file_id: 'a', disposition: 'keeper' }, { file_id: 'b', disposition: 'unwanted' }],
  });
});

it('opens the group a refusal names when the copy to keep is not in this one', async () => {
  mount(
    [group('bytes:g', [member('a', 'unwanted')]), group('payload:wide', [member('z')])],
    refusal('payload:wide', { file_id: 'z', path: 'Music/z.flac' }),
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Save decisions' }));
  expect(screen.queryByRole('button', { name: 'Keep that copy' })).toBeNull();

  fireEvent.click(await screen.findByRole('button', { name: 'Open group payload:wide' }));

  expect(await screen.findByText('Music/z.flac', { selector: 'td p' })).toBeTruthy();
});

it('says a group is settled by a wider one and opens that one', async () => {
  mount([group('bytes:g', [member('a')], 'payload:wide'), group('payload:wide', [member('z')])]);
  expect(await screen.findByText('Settled by a wider group')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Open the wider group' }));

  expect(await screen.findByText('Music/z.flac', { selector: 'td p' })).toBeTruthy();
});
