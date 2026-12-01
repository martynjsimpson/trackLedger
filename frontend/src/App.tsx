import { useState } from 'react';
import { AppShell, Burger, Group, NavLink, ScrollArea, Stack, Text, UnstyledButton } from '@mantine/core';
import { useDisclosure } from '@mantine/hooks';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from './api';
import { LoginPage } from './pages/LoginPage';
import { OverviewPage } from './pages/OverviewPage';
import { CataloguePage } from './pages/CataloguePage';
import { JobsPage } from './pages/JobsPage';
import { SettingsPage } from './pages/SettingsPage';

/**
 * Application shell.
 *
 * Navigation lists only what exists. PRD §8.2 specifies Overview, Catalogue,
 * Jobs and Settings for release 0.2; the rest arrives as the functionality
 * does, rather than sitting there disabled.
 */

type Page = 'overview' | 'catalogue' | 'jobs' | 'settings';

const PAGES: { key: Page; label: string; description: string }[] = [
  { key: 'overview', label: 'Overview', description: 'Issues and scan status' },
  { key: 'catalogue', label: 'Catalogue', description: 'Browse and filter files' },
  { key: 'jobs', label: 'Jobs', description: 'Background work and scan history' },
  { key: 'settings', label: 'Settings', description: 'Library and system status' },
];

export function App() {
  const client = useQueryClient();
  const [opened, { toggle }] = useDisclosure();
  const [page, setPage] = useState<Page>('overview');
  const [catalogueIssue, setCatalogueIssue] = useState('');

  const session = useQuery({ queryKey: ['session'], queryFn: api.session, retry: false });
  const logout = useMutation({
    mutationFn: api.logout,
    onSuccess: () => {
      client.clear();
      void session.refetch();
    },
  });

  if (session.isPending) return null;

  if (!session.data?.authenticated) {
    return <LoginPage onSuccess={() => void session.refetch()} />;
  }

  const openIssue = (issue: string) => {
    setCatalogueIssue(issue);
    setPage('catalogue');
  };

  return (
    <AppShell
      header={{ height: 56 }}
      navbar={{ width: 240, breakpoint: 'sm', collapsed: { mobile: !opened } }}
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
              read-only catalogue
            </Text>
          </Group>
          <Group gap="sm">
            <Text size="sm" c="dimmed">
              {session.data.username}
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
          <Stack gap={2}>
            {PAGES.map((item) => (
              <NavLink
                key={item.key}
                active={page === item.key}
                label={item.label}
                description={item.description}
                onClick={() => {
                  if (item.key !== 'catalogue') setCatalogueIssue('');
                  setPage(item.key);
                }}
              />
            ))}
          </Stack>
        </ScrollArea>
      </AppShell.Navbar>

      <AppShell.Main>
        {page === 'overview' && <OverviewPage onOpenFilter={openIssue} />}
        {page === 'catalogue' && <CataloguePage key={catalogueIssue} initialIssue={catalogueIssue} />}
        {page === 'jobs' && <JobsPage />}
        {page === 'settings' && <SettingsPage />}
      </AppShell.Main>
    </AppShell>
  );
}
