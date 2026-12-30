import { useContext } from 'react';
import { Button, Group, Stack, Text } from '@mantine/core';
import type { Workspace } from '../api';
import { NavigationContext, PAGE_NAME, type PageKey } from './navigation';
import { useWorkspace } from './useWorkspace';

/** What a page is for, what it is still waiting for and where to go after it. */

interface Intro {
  about: string;
  /** The clean-up step whose unmet need is the page's. */
  stage?: string;
  /** What has to wait, where that is not the whole page. */
  waits?: string;
  next?: PageKey;
}

const INTROS: Record<Exclude<PageKey, 'overview'>, Intro> = {
  catalogue: { about: 'Every file in your library, with its tags and any issues.' },
  duplicates: {
    about: 'Find copies of the same audio and choose which to keep. Nothing is moved or deleted.',
    stage: 'duplicates',
    next: 'metadata',
  },
  metadata: {
    about: 'Find out what your tracks are and fill in their details. Nothing here changes a file.',
    stage: 'musicbrainz',
    waits: 'Looking tracks up',
    next: 'naming',
  },
  naming: {
    about: 'Choose how folders and files would be named, and plan moves. Nothing is renamed yet.',
    stage: 'naming',
    next: 'proposals',
  },
  proposals: {
    about: 'Approve or reject the changes TrackLedger suggests. Approving changes no file.',
    stage: 'approve',
    next: 'batch',
  },
  batch: {
    about: 'Check your approved changes together and confirm them. No file is changed yet.',
    stage: 'batch',
    next: 'overview',
  },
  jobs: { about: 'Work running in the background, and what has run before.' },
  settings: { about: 'Turn services on or off, and see how your library is set up.' },
};

export function PageIntro({ page }: { page: keyof typeof INTROS }) {
  const { about, stage, waits, next } = INTROS[page];
  const open = useContext(NavigationContext);
  const unmet = (data: Workspace) => {
    const found = data.stages?.find((candidate) => candidate.key === stage);
    return found?.state === 'waiting' ? found.waiting_for : null;
  };
  const { data } = useWorkspace({ enabled: !!stage, waiting: (loaded) => !!unmet(loaded) });
  const need = data && unmet(data);

  return (
    <Stack gap={4}>
      <Text size="sm" c="dimmed">
        {about}
      </Text>
      <Group gap="xs">
        {need && (
          <Text size="sm">
            {waits ? `${waits} is waiting for` : 'Waiting for'} {need.what}.
          </Text>
        )}
        {next && open && (
          <Button size="compact-sm" variant="default" onClick={() => open(next)}>
            Next: {PAGE_NAME[next]}
          </Button>
        )}
      </Group>
    </Stack>
  );
}
