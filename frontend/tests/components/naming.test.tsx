// @vitest-environment jsdom
//
// The Naming page: a sample that follows the typing, and a stored preview that
// claims nothing has moved (ADR-0049 to ADR-0051).
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { useState } from 'react';
import { expect, it } from 'vitest';

import type { PathPreview, PathStatus, PathTemplate, SavedNaming } from '../../src/api';
import type { NamingDraft } from '../../src/components/namingText';
import { NamingPage } from '../../src/pages/NamingPage';
import {
  API, installDomPolyfills, json, mockFetch, renderWithProviders, type RouteHandler,
} from '../support/app';

installDomPolyfills();

const template: PathTemplate = {
  schema: 1, mode: 'template', engine: 1,
  folder: { preset: 'artist', pattern: '{main_artist}' },
  filename: { preset: 'custom', pattern: '{title}' },
  track_digits: 2, replacement: '_', articles: ['The'], article_style: 'keep', max_name_bytes: 255,
  fallbacks: { artist: 'Unknown Artist', album: 'Unknown Album', year: 'Unknown Year', genre: 'Unknown Genre' },
};

const saved: SavedNaming = {
  version: 1, saved_at: null, template,
  folder_presets: [{ key: 'artist', label: 'Artist', pattern: '{main_artist}' }],
  filename_presets: [], fields: [], reserved_places: ['_quarantine'],
};

const notes = { fallbacks: [], left_out: [], shortened: false };

const row = (name: string, status: PathStatus, projected: string) => ({
  file_id: name, current_path: name, projected_path: projected, status, notes,
});

const preview: PathPreview = {
  id: 'p1', created_at: '2026-12-27T09:00:00Z', template, saved_version: null,
  counts: { tracks: 120, moves: 116, unchanged: 1, clash: 3, no_title: 0, reserved: 0 },
  clash_groups: 1, other_files_staying: 4,
  used: { state: 'approved', files_with_approved_changes: 7, set_aside: 2, approvals_not_counted: 0 },
  changed_since: [],
};

function mount(routes: Record<string, RouteHandler> = {}) {
  const net = mockFetch({
    [`${API}/naming/template`]: () => json(saved),
    [`${API}/naming/check`]: (request) => {
      const sent = (JSON.parse(request.body ?? '{}') as { template: PathTemplate }).template;
      const pattern = sent.filename.pattern;
      if (pattern.includes('{nope}')) {
        const problem = { where: 'filename', code: 'unknown_field', message: 'There is no field called {nope}.', position: 0 };
        return json({ valid: false, problems: [problem], examples: [] });
      }
      return json({
        valid: true, problems: [],
        examples: [{ tags: { title: 'Title' }, current_path: 'Unsorted/a.mp3', projected_path: `sample of ${pattern}.mp3`, status: 'moves', notes }],
      });
    },
    [`${API}/naming/previews/latest`]: () => json(preview),
    [`${API}/naming/previews/p1/files`]: (request) => {
      const asked = new URL(request.url, 'http://x').searchParams;
      const status = asked.get('status') as PathStatus | null;
      const total = status ? preview.counts[status] : preview.counts.tracks;
      return json({
        files: [status === 'clash' ? row('in/c.mp3', 'clash', 'A/same.mp3') : row('A/kept.mp3', 'unchanged', 'A/kept.mp3')],
        total, page: Number(asked.get('page')), pages: Math.ceil(total / 50),
      });
    },
    [`${API}/naming/previews/p1/clashes`]: () =>
      json({
        total: 1, page: 1, pages: 1,
        clashes: [{
          position: 1, kind: 'occupied', differs_by: 'case', place: 'A/Held.mp3', member_count: 2,
          message: 'Another file that is staying where it is already has this name.',
          members: [
            { file_id: 's', current_path: 'A/Held.mp3', projected_path: 'A/Held.mp3', moves: false },
            { file_id: 'm', current_path: 'in/held.mp3', projected_path: 'A/held.mp3', moves: true },
          ],
        }],
      }),
    ...routes,
  });
  renderWithProviders(<Held />);
  return net;
}

/** The application holds the unsaved edits, so the harness must too. */
function Held() {
  const [draft, setDraft] = useState<NamingDraft | null>(null);
  return (
    <NamingPage draft={draft} onDraft={setDraft} onOpenProposals={() => undefined} onOpenDuplicates={() => undefined} />
  );
}

it('names every clashing file as blocking and marks a path that would not change', async () => {
  mount();

  expect(await screen.findByText('Blocking: 1 clash')).toBeTruthy();
  expect(await screen.findByRole('button', { name: 'Details of A/Held.mp3' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Details of in/held.mp3' })).toBeTruthy();
  const staying = screen.getByRole('button', { name: 'Details of A/Held.mp3' }).closest('li') as HTMLElement;
  expect(staying.textContent).toContain('Stays where it is');
  expect(screen.getByText('Would be: A/held.mp3')).toBeTruthy();

  const kept = (await screen.findByRole('button', { name: 'Details of A/kept.mp3' })).closest('tr') as HTMLElement;
  expect(within(kept).getByText('No change')).toBeTruthy();
  expect(screen.getByText(/^Uses your approved changes/).textContent).toContain(
    '7 files with approved changes, and 2 approved to be set aside are left out',
  );
});

it('asks for the filtered and paged rows it shows and totals them as counted', async () => {
  const net = mount();
  await screen.findByRole('button', { name: 'Details of A/kept.mp3' });
  const asked = () =>
    new URL(net.requests.filter((r) => r.url.includes('/files?')).at(-1)?.url ?? '', 'http://x').searchParams;

  fireEvent.click(screen.getByRole('button', { name: '2' }));
  await waitFor(() => expect(asked().get('page')).toBe('2'));

  fireEvent.change(screen.getByLabelText('Result', { selector: 'select' }), { target: { value: 'clash' } });
  expect(await screen.findByRole('button', { name: 'Details of in/c.mp3' })).toBeTruthy();
  expect([asked().get('status'), asked().get('page')]).toEqual(['clash', '1']);
  expect(screen.getByText('3 tracks')).toBeTruthy();
});

it('updates the sample without saving, and shows a malformed pattern its error instead of a path', async () => {
  const net = mount({ [`${API}/naming/previews/latest`]: () => json(null) });
  const box = await screen.findByLabelText('Filename pattern');

  fireEvent.change(box, { target: { value: '{song}' } });
  expect(await screen.findByText('sample of {song}.mp3')).toBeTruthy();

  fireEvent.change(box, { target: { value: '{nope}' } });
  expect(await screen.findByText('There is no field called {nope}. (character 1)')).toBeTruthy();
  expect(screen.queryByRole('heading', { name: 'Sample' })).toBeNull();
  expect(screen.queryByText(/^sample of/)).toBeNull();
  for (const name of ['Save template', 'Preview library']) {
    expect(screen.getByRole<HTMLButtonElement>('button', { name }).disabled).toBe(true);
  }
  expect(net.requests.filter((r) => r.method === 'PUT')).toHaveLength(0);
});

it('shows a preview that was finished although its reply was lost', async () => {
  let made = false;
  mount({
    [`${API}/naming/previews/latest`]: () => json(made ? preview : null),
    [`${API}/naming/previews`]: () => {
      made = true;
      return new Response('<html>Gateway timeout</html>', { status: 504 });
    },
  });
  const button = await screen.findByRole<HTMLButtonElement>('button', { name: 'Preview library' });
  await waitFor(() => expect(button.disabled).toBe(false));

  fireEvent.click(button);

  expect(await screen.findByText('Blocking: 1 clash')).toBeTruthy();
  expect(screen.queryByText('No new preview')).toBeNull();
});

it('opens the preview list on the status another page asked for', async () => {
  const net = mockFetch({
    [`${API}/naming/template`]: () => json(saved),
    [`${API}/naming/previews/latest`]: () => json(preview),
    [`${API}/naming/previews/p1/files`]: () => json({ files: [], total: 0, page: 1, pages: 0 }),
  });
  renderWithProviders(
    <NamingPage
      initial={{ status: 'clash' }}
      draft={null}
      onDraft={() => undefined}
      onOpenProposals={() => undefined}
      onOpenDuplicates={() => undefined}
    />,
  );

  await waitFor(() =>
    expect(net.requests.some((r) => r.url.includes('/naming/previews/p1/files?status=clash'))).toBe(true),
  );
});
