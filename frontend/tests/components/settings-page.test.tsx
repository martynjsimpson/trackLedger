// @vitest-environment jsdom
//
// The Settings page's two honest-failure paths: the API cannot be reached, and the
// web and backend images are different releases. Neither had been exercised: the
// dev build reports version "dev", which the mismatch check deliberately excludes,
// so the warning had only ever been reasoned about. The web version is replaced
// here (it is baked in at build time) to put a real release number on the page.
import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const web = vi.hoisted(() => ({ version: 'dev' }));

vi.mock('../../src/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../../src/api')>();
  return {
    ...original,
    get webVersion() {
      return { version: web.version, buildSha: null };
    },
  };
});

import { SettingsPage } from '../../src/pages/SettingsPage';
import { API, installDomPolyfills, json, mockFetch, renderWithProviders } from '../support/app';

installDomPolyfills();
beforeEach(() => {
  web.version = 'dev';
});

const status = { state: 'ok', version: '1.0.0', build_sha: null, checks: [] };

function routes(backendVersion: string, systemStatus: () => Response = () => json(status)) {
  return mockFetch({
    [`${API}/system/status`]: systemStatus,
    [`${API}/catalogue/overview`]: () => json({ library: null }),
    [`${API}/version`]: () => json({ version: backendVersion, build_sha: null }),
  });
}

describe('image version mismatch', () => {
  it('warns, naming both versions and the variable to change, when the releases differ', async () => {
    web.version = '1.0.0';
    routes('1.1.0');
    renderWithProviders(<SettingsPage />);

    const alert = await screen.findByText('Image versions do not match');
    const region = alert.closest('[role="alert"]') as HTMLElement;
    expect(region.textContent).toContain('web image is 1.0.0');
    expect(region.textContent).toContain('backend is 1.1.0');
    expect(region.textContent).toContain('TRACKLEDGER_VERSION');
  });

  it('says nothing when both images are the same release', async () => {
    web.version = '1.1.0';
    routes('1.1.0');
    renderWithProviders(<SettingsPage />);
    await screen.findByText('Backend image');
    await screen.findAllByText('1.1.0');
    expect(screen.queryByText('Image versions do not match')).toBeNull();
  });

  it('says nothing for a development build, whatever the backend reports', async () => {
    web.version = 'dev';
    routes('1.1.0');
    renderWithProviders(<SettingsPage />);
    await screen.findAllByText('1.1.0');
    expect(screen.queryByText('Image versions do not match')).toBeNull();
  });

  it('does not accuse anyone before the backend has answered', async () => {
    web.version = '1.0.0';
    mockFetch({
      [`${API}/system/status`]: () => json(status),
      [`${API}/catalogue/overview`]: () => json({ library: null }),
      [`${API}/version`]: () => json({ message: 'down' }, 503),
    });
    renderWithProviders(<SettingsPage />);
    await screen.findByText('Release');
    expect(screen.queryByText('Image versions do not match')).toBeNull();
  });
});

describe('the API cannot be reached', () => {
  it('shows the failure instead of an empty or stale report', async () => {
    routes('1.0.0', () => json({ code: 'http_503', message: 'The database is down.' }, 503));
    renderWithProviders(<SettingsPage />);

    expect(await screen.findByText('The database is down.')).toBeTruthy();
    expect(screen.queryByText('database')).toBeNull();
  });

  it('shows a readable message when the connection itself fails', async () => {
    mockFetch({});
    vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('Failed to fetch'));
    renderWithProviders(<SettingsPage />);
    expect(await screen.findByText('Failed to fetch')).toBeTruthy();
  });
});
