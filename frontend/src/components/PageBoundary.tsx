import { Component, type ReactNode } from 'react';
import { Alert, Button, Stack, Text } from '@mantine/core';

/**
 * Keeps a page that fails to load or crashes from taking the navigation and the
 * player with it. Key it by page, so that choosing another one clears it.
 */
export class PageBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  override state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  override render() {
    if (!this.state.failed) return this.props.children;
    return (
      <Alert color="red" title="This page could not be shown">
        <Stack gap="xs" align="flex-start">
          <Text size="sm">Reload to try again. An update can cause this.</Text>
          <Text size="sm">Reloading stops playback and loses unsaved naming changes.</Text>
          {/* A reload, not a retry: a failed import stays failed until then. */}
          <Button size="compact-sm" onClick={() => window.location.reload()}>
            Reload
          </Button>
        </Stack>
      </Alert>
    );
  }
}
