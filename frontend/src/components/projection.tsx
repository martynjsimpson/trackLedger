import { Alert, Text } from '@mantine/core';
import type { CatalogueView } from '../api';

/** Plain words for the observed and projected views, shared so they cannot differ. */

export const VIEW_LABEL: Record<CatalogueView, string> = {
  observed: 'As it is now',
  approved: 'With approved changes',
  all_proposed: 'With every proposal',
};

export function ProjectedNotice({ view }: { view: Exclude<CatalogueView, 'observed'> }) {
  return (
    <Alert color="violet" variant="light" title="Projected. Your files have not changed.">
      <Text size="sm">
        {view === 'approved'
          ? 'This shows how things would look with the changes you have approved.'
          : 'This shows how things would look with every proposal you have not rejected, approved or not.'}
      </Text>
    </Alert>
  );
}

export const stateWords = (state: string) =>
  state === 'quarantined' ? 'Set aside' : state === 'present' ? 'In the library' : state;
