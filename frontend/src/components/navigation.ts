import { createContext } from 'react';

export type PageKey =
  | 'overview' | 'catalogue' | 'duplicates' | 'proposals' | 'batch' | 'naming' | 'metadata'
  | 'jobs' | 'settings';

/** One name for each page, used by the menu and by the buttons that lead to it. */
export const PAGE_NAME: Record<PageKey, string> = {
  overview: 'Overview',
  catalogue: 'Catalogue',
  duplicates: 'Duplicates',
  metadata: 'Metadata',
  naming: 'Naming',
  proposals: 'Proposals',
  batch: 'Batch',
  jobs: 'Jobs',
  settings: 'Settings',
};

/** Opens a page from anywhere inside the application. Null outside it. */
export const NavigationContext = createContext<((page: PageKey) => void) | null>(null);
