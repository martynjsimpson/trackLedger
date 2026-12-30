// @vitest-environment jsdom
//
// Answers about inherited metadata: what may still be answered, and what was
// declined and can be taken back. The API is faked in its published shape.
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { expect, it } from 'vitest';
import { GroupDetailDrawer } from '../../src/components/GroupDetailDrawer';
import { API, installDomPolyfills, json, mockFetch, refusal } from '../support/app';
import { renderPage } from '../support/catalogue';

installDomPolyfills();

it('shows why a kept answer no longer applies, without asking again', async () => {
  mockFetch({
    [`${API}/duplicates/group`]: () => json({
      group_key: 'bytes:g', relation: 'bytes', meaning: { label: 'Identical files' }, member_count: 0,
      members: [], recommendation: null, stale_decisions: [], decision_history: [], declined: [],
      inheritance: [{
        id: 'i1', field: 'album', target_file_id: 'f1', source_file_id: 'f2', proposed_value: 'Ambient',
        proposed_asset_sha256: null, conflict: false, conflicting_values: [],
        rationale: 'Your answer is kept but no longer matches this group.', intent: 'accepted', applies: false,
      }],
    }),
  });
  renderPage(<GroupDetailDrawer groupKey="bytes:g" onClose={() => undefined} />);

  expect(await screen.findByText('Your answer is kept but no longer matches this group.')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Accept' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Decline' })).toBeNull();
});

const suggestion = {
  id: 'i1', field: 'genre', target_file_id: 'f1', source_file_id: 'f2', proposed_value: 'House',
  proposed_asset_sha256: null, conflict: false, conflicting_values: [], rationale: null,
  intent: 'proposed', applies: true,
};
const declinedTag = {
  field: 'album', value: 'Ambient', asset_sha256: null, ids: ['d1', 'd2'], declined_at: '2026-01-02T00:00:00Z',
};
const declinedArt = {
  field: 'artwork', value: null, asset_sha256: 'abcdef0123456789', ids: ['d3'], declined_at: '2026-01-01T00:00:00Z',
};

const group = (inheritance: unknown[], declined: unknown[]) => json({
  group_key: 'bytes:g', relation: 'bytes', meaning: { label: 'Identical files' }, member_count: 0,
  members: [], recommendation: null, stale_decisions: [], decision_history: [], inheritance, declined,
});

const open = () => renderPage(<GroupDetailDrawer groupKey="bytes:g" onClose={() => undefined} />);

it('shows no declined section when nothing was declined', async () => {
  mockFetch({ [`${API}/duplicates/group`]: () => group([suggestion], []) });
  open();

  expect(await screen.findByText('Metadata the keeper is missing')).toBeTruthy();
  expect(screen.queryByText('What you declined')).toBeNull();
});

it('lists declined tags and artwork, and takes back every id of one value', async () => {
  let declined: unknown[] = [declinedTag, declinedArt];
  const { requests } = mockFetch({
    [`${API}/duplicates/declined/revoke`]: () => {
      declined = [declinedArt];
      return json({ revoked: 2 });
    },
    [`${API}/duplicates/group`]: () => group([], declined),
  });
  open();

  expect(await screen.findByText('Ambient')).toBeTruthy();
  expect(screen.getByText('embedded artwork')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Take back artwork: image abcdef01' })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Take back album: Ambient' }));

  await waitFor(() => expect(screen.queryByText('Ambient')).toBeNull());
  const posted = requests.find((r) => r.method === 'POST');
  expect(JSON.parse(posted?.body ?? '')).toEqual({ ids: ['d1', 'd2'] });
});

it('says why a take back failed and keeps the value listed', async () => {
  mockFetch({
    [`${API}/duplicates/declined/revoke`]: () => refusal(404, 'That decline no longer exists.'),
    [`${API}/duplicates/group`]: () => group([], [declinedTag]),
  });
  open();

  fireEvent.click(await screen.findByRole('button', { name: 'Take back album: Ambient' }));

  expect(await screen.findByText('That decline no longer exists.')).toBeTruthy();
  expect(screen.getByText('Ambient')).toBeTruthy();
});

it('says why an answer was refused and keeps the suggestion', async () => {
  mockFetch({
    [`${API}/duplicates/inheritance/i1`]: () => refusal(409, 'This suggestion has no value left.'),
    [`${API}/duplicates/group`]: () => group([suggestion], []),
  });
  open();

  fireEvent.click(await screen.findByRole('button', { name: 'Decline' }));

  expect(await screen.findByText('This suggestion has no value left.')).toBeTruthy();
  expect(screen.getByText('Metadata the keeper is missing')).toBeTruthy();
});

it.each([
  ['Accept', 'accepted'],
  ['Decline', 'declined'],
])('sends %s and reloads the group', async (name, intent) => {
  let answered = false;
  const { requests } = mockFetch({
    [`${API}/duplicates/inheritance/i1`]: () => {
      answered = true;
      return json({ intent, note: '' });
    },
    [`${API}/duplicates/group`]: () => group(answered ? [] : [suggestion], []),
  });
  open();

  fireEvent.click(await screen.findByRole('button', { name }));

  await waitFor(() => expect(screen.queryByText('Metadata the keeper is missing')).toBeNull());
  expect(JSON.parse(requests.find((r) => r.method === 'POST')?.body ?? '')).toEqual({ intent });
});
