import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { Drawer, MantineProvider, Modal, createTheme } from '@mantine/core';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import '@mantine/core/styles.css';
import './layout.css';
import { App } from './App';

// Dark only, per PRD §8.2. The 0.1 shell had a light/dark toggle; removing it
// is a deliberate decision rather than drift.
const theme = createTheme({
  primaryColor: 'indigo',
  components: {
    Drawer: Drawer.extend({
      styles: { inner: { bottom: 'var(--app-shell-footer-offset, 0px)' } },
    }),
    Modal: Modal.extend({
      styles: {
        inner: { bottom: 'var(--app-shell-footer-offset, 0px)' },
        content: { maxHeight: 'calc(100dvh - var(--app-shell-footer-offset, 0px) - 2 * var(--modal-y-offset))' },
      },
    }),
  },
  fontFamily:
    '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif',
  fontFamilyMonospace: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
  defaultRadius: 'md',
});

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // The status page should reflect the system now, not a cached snapshot.
      staleTime: 0,
      refetchOnWindowFocus: true,
      retry: 1,
    },
  },
});

const container = document.getElementById('root');
if (!container) {
  throw new Error('Root element missing from index.html');
}

createRoot(container).render(
  <StrictMode>
    <MantineProvider theme={theme} forceColorScheme="dark">
      <QueryClientProvider client={queryClient}>
        <App />
      </QueryClientProvider>
    </MantineProvider>
  </StrictMode>,
);
