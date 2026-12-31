import { QueueToggle } from './components/QueueToggle';
import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import {
  AppShell, Burger, Group, Loader, NavLink, ScrollArea, Stack, Text, UnstyledButton,
} from '@mantine/core';
import { useDisclosure } from '@mantine/hooks';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, api } from './api';
import { LoginPage } from './pages/LoginPage';
import type { WorkspaceTarget } from './api';
import type { CatalogueTarget } from './pages/CataloguePage';
import type { SettingsSection } from './pages/SettingsPage';
import type { NamingDraft } from './components/namingText';
import { PageBoundary } from './components/PageBoundary';
import { NavigationContext, PAGE_NAME, type PageKey } from './components/navigation';
import { DockedPlayer, PLAYER_FOOTER_HEIGHT } from './components/DockedPlayer';
import { PlaybackProvider, usePlayback } from './playback/PlaybackProvider';

// Each page's code is fetched the first time it is opened.
const OverviewPage = lazy(async () => ({ default: (await import('./pages/OverviewPage')).OverviewPage }));
const CataloguePage = lazy(async () => ({ default: (await import('./pages/CataloguePage')).CataloguePage }));
const DuplicatesPage = lazy(async () => ({ default: (await import('./pages/DuplicatesPage')).DuplicatesPage }));
const ProposalsPage = lazy(async () => ({ default: (await import('./pages/ProposalsPage')).ProposalsPage }));
const BatchPage = lazy(async () => ({ default: (await import('./pages/BatchPage')).BatchPage }));
const NamingPage = lazy(async () => ({ default: (await import('./pages/NamingPage')).NamingPage }));
const MetadataPage = lazy(async () => ({ default: (await import('./pages/MetadataPage')).MetadataPage }));
const JobsPage = lazy(async () => ({ default: (await import('./pages/JobsPage')).JobsPage }));
const SettingsPage = lazy(async () => ({ default: (await import('./pages/SettingsPage')).SettingsPage }));

/**
 * Application shell.
 *
 * Navigation lists only what exists. PRD §8.2 specifies Overview, Catalogue,
 * Jobs and Settings for release 0.2; the rest arrives as the functionality
 * does, rather than sitting there disabled. Release 0.3 adds Duplicates.
 */

type Page = PageKey;

const DESCRIPTIONS: Record<Page, string> = {
  overview: 'Where you are and what is next',
  catalogue: 'Browse and filter files',
  duplicates: 'Choose which copies to keep',
  metadata: 'Find out what your tracks are',
  naming: 'Preview how files would be named',
  proposals: 'Approve or reject suggested changes',
  batch: 'Review and confirm approved changes',
  jobs: 'Background work and scan history',
  settings: 'Turn things on or off, and system status',
};

/** The menu, grouped in the order the clean-up runs. */
const MENU: { heading: string | null; pages: Page[] }[] = [
  { heading: null, pages: ['overview'] },
  { heading: 'Library', pages: ['catalogue'] },
  { heading: 'Clean up', pages: ['duplicates', 'metadata', 'naming'] },
  { heading: 'Approve', pages: ['proposals', 'batch'] },
  { heading: 'System', pages: ['jobs', 'settings'] },
];

/**
 * Session gate. The playback provider is rendered only while authenticated, so
 * signing out or losing authentication unmounts it, which stops the audio and
 * drops every piece of playback state, queue included. Pages are children of
 * the provider and the audio element is its sibling, so navigating between
 * them cannot remount the element.
 */
export function App() {
  const session = useQuery({ queryKey: ['session'], queryFn: api.session, retry: false });

  if (session.isPending) return null;

  if (!session.data?.authenticated) {
    return <LoginPage onSuccess={() => void session.refetch()} />;
  }

  return (
    <PlaybackProvider>
      <Shell username={session.data.username} refetchSession={() => void session.refetch()} />
    </PlaybackProvider>
  );
}

function Shell({ username, refetchSession }: { username: string | undefined; refetchSession: () => void }) {
  const client = useQueryClient();
  const [opened, { toggle, close }] = useDisclosure();
  const [target, setTarget] = useState<{ page: Page; filters: WorkspaceTarget['filters'] }>({
    page: 'overview',
    filters: {},
  });
  const { page, filters } = target;
  const playback = usePlayback();
  // Held here so unsaved naming edits survive a visit to another page.
  const [namingDraft, setNamingDraft] = useState<NamingDraft | null>(null);

  // The one place a session ends. Clearing the query cache and clearing
  // playback are different things, so both happen here. Entry points: the
  // logout mutation; any API call answered 401 (below); the media request
  // itself being refused (PlaybackProvider); and the session query resolving
  // unauthenticated, which unmounts the provider and so stops the audio.
  const { reset } = playback;
  const endSession = useCallback(() => {
    reset();
    client.clear();
    refetchSession();
  }, [reset, client, refetchSession]);

  useEffect(() => {
    const isDead = (error: unknown) => error instanceof ApiError && error.isUnauthorised;
    const offQueries = client.getQueryCache().subscribe((event) => {
      if (event.type === 'updated' && event.action.type === 'error' && isDead(event.action.error)) endSession();
    });
    const offMutations = client.getMutationCache().subscribe((event) => {
      if (event.type === 'updated' && event.action.type === 'error' && isDead(event.action.error)) endSession();
    });
    return () => {
      offQueries();
      offMutations();
    };
  }, [client, endSession]);

  const logout = useMutation({ mutationFn: api.logout, onSuccess: endSession });

  const open = useCallback((next: Page, nextFilters: WorkspaceTarget['filters'] = {}) => {
    // A link well down one page must not land part way down the next.
    document.documentElement.scrollTop = 0;
    setTarget({ page: next, filters: nextFilters });
  }, []);

  const openCatalogue = (chosen: CatalogueTarget) => open('catalogue', { ...chosen });
  const openMetadata = (fileId: string) => open('metadata', { file: fileId });

  const openSettings = (section: SettingsSection) => open('settings', { section });

  const openIssue = (issue: string) => {
    // The Overview's duplicate tiles are not catalogue filters — they are a
    // different workspace — so they navigate rather than filtering a list that
    // cannot express them.
    if (issue.startsWith('duplicate_')) {
      open('duplicates');
      return;
    }
    openCatalogue({ issue });
  };

  return (
    <AppShell
      header={{ height: 56 }}
      navbar={{ width: 240, breakpoint: 'sm', collapsed: { mobile: !opened } }}
      // Space is reserved only once playback is first requested, and the
      // footer spans the full width including the navigation column.
      footer={playback.state.current ? { height: PLAYER_FOOTER_HEIGHT } : undefined}
      padding="lg"
    >
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          <Group gap="sm">
            <Burger opened={opened} onClick={toggle} hiddenFrom="sm" size="sm" />
            <Text fw={700} size="lg">
              TrackLedger
            </Text>
            <Text size="xs" c="dimmed" visibleFrom="sm">
              read-only catalogue and review
            </Text>
          </Group>
          <Group gap="sm">
            {!playback.state.current && playback.state.queue.length > 0 && <QueueToggle />}
            <Text size="sm" c="dimmed" visibleFrom="xs">
              {username}
            </Text>
            <UnstyledButton onClick={() => logout.mutate()}>
              <Text size="sm" c="indigo">
                Sign out
              </Text>
            </UnstyledButton>
          </Group>
        </Group>
      </AppShell.Header>

      <AppShell.Navbar p="sm">
        <ScrollArea>
          <Stack gap="xs">
            {MENU.map(({ heading, pages }, index) => (
              <Stack
                key={heading ?? 'start'}
                gap={2}
                role={heading ? 'group' : undefined}
                aria-labelledby={heading ? `menu-group-${index}` : undefined}
              >
                {heading && (
                  <Text id={`menu-group-${index}`} size="xs" fw={700} c="dimmed" tt="uppercase" px="sm">
                    {heading}
                  </Text>
                )}
                {pages.map((key) => (
                  <NavLink
                    key={key}
                    active={page === key}
                    label={PAGE_NAME[key]}
                    description={DESCRIPTIONS[key]}
                    onClick={() => {
                      // The page already showing keeps what it was opened with.
                      if (key !== page) open(key);
                      // On a phone the menu covers the page.
                      close();
                    }}
                  />
                ))}
              </Stack>
            ))}
          </Stack>
        </ScrollArea>
      </AppShell.Navbar>

      <AppShell.Main>
        <NavigationContext.Provider value={open}>
          <PageBoundary key={page}>
            <Suspense fallback={<Loader aria-label="Loading page" />}>
              {page === 'overview' && (
                <OverviewPage
                  onOpenFilter={openIssue}
                  onOpen={(chosen) => open(chosen.page, chosen.filters)}
                />
              )}
              {page === 'catalogue' && (
                <CataloguePage
                  key={JSON.stringify(filters)}
                  initialIssue={(filters as CatalogueTarget).issue}
                  initialView={(filters as CatalogueTarget).view}
                  initialState={(filters as CatalogueTarget).state}
                  initialQuality={(filters as CatalogueTarget).quality}
                  onOpenMetadata={openMetadata}
                />
              )}
              {page === 'duplicates' && <DuplicatesPage initial={filters} />}
              {page === 'proposals' && (
                <ProposalsPage
                  onOpenCatalogue={openCatalogue}
                  onOpenBatch={() => open('batch')}
                  onOpenNaming={() => open('naming')}
                  onOpenMetadata={openMetadata}
                  initialFilters={filters}
                />
              )}
              {page === 'batch' && (
                <BatchPage
                  onOpenProposals={(conflictsOnly) =>
                    open('proposals', conflictsOnly ? { decision: 'approved', has_conflict: 'true' } : {})
                  }
                />
              )}
              {page === 'naming' && (
                <NamingPage
                  key={JSON.stringify(filters)}
                  initial={filters}
                  draft={namingDraft}
                  onDraft={setNamingDraft}
                  onOpenProposals={() => open('proposals')}
                  onOpenDuplicates={() => open('duplicates')}
                  onOpenMetadata={openMetadata}
                />
              )}
              {page === 'metadata' && (
                <MetadataPage
                  key={JSON.stringify(filters)}
                  initialFile={typeof filters.file === 'string' ? filters.file : null}
                  initial={filters}
                  onOpenProposals={(proposal) => open('proposals', proposal ? { proposal } : {})}
                  onOpenCatalogue={openCatalogue}
                  onOpenNaming={() => open('naming')}
                  onOpenSettings={openSettings}
                />
              )}
              {page === 'jobs' && <JobsPage />}
              {page === 'settings' && (
                <SettingsPage
                  section={filters.section as SettingsSection | undefined}
                  onOpenProposals={() => open('proposals')}
                />
              )}
            </Suspense>
          </PageBoundary>
        </NavigationContext.Provider>
      </AppShell.Main>

      <DockedPlayer />
    </AppShell>
  );
}
