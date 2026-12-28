// @vitest-environment jsdom
//
// An answer that no longer matches its group is kept: offering to answer it
// again would record a decision about a transfer that is not on offer.
import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { GroupDetailDrawer } from '../../src/components/GroupDetailDrawer';
import { API, installDomPolyfills, json, mockFetch } from '../support/app';
import { renderPage } from '../support/catalogue';

installDomPolyfills();

it('shows why a kept answer no longer applies, without asking again', async () => {
  mockFetch({
    [`${API}/duplicates/group`]: () => json({
      group_key: 'bytes:g', relation: 'bytes', meaning: { label: 'Identical files' }, member_count: 0,
      members: [], recommendation: null, stale_decisions: [], decision_history: [],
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
