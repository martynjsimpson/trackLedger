import { useState } from 'react';
import { Button, Group, Modal, Stack, Text } from '@mantine/core';
import { usePlayback } from '../playback/PlaybackProvider';

export function QueueToggle() {
  const { state, command } = usePlayback();
  const [open, setOpen] = useState(false);
  const skipped = state.skips?.length ?? 0;
  return (
    <>
      <Button
        size="compact-xs"
        variant="light"
        color={skipped ? 'orange' : undefined}
        aria-label={`Queue (${state.queue.length})`}
        title="Upcoming queue"
        onClick={() => setOpen(true)}
      >
        ≡ {state.queue.length}
        {skipped > 0 && <span role="status"> · {skipped} skipped</span>}
      </Button>
      <Modal opened={open} onClose={() => setOpen(false)} title="Playback queue" size="sm">
        <Stack gap="xs" style={{ overflowWrap: 'anywhere' }}>
          <Text fw={600}>Current</Text>
          <Text size="sm">{state.current?.path ?? 'Nothing playing'}</Text>
          <Group justify="space-between">
            <Text fw={600}>Upcoming</Text>
            <Button size="compact-xs" variant="subtle" onClick={() => command({ type: 'clear' })}>
              Clear upcoming
            </Button>
          </Group>
          {state.queue.map((item, index) => (
            <div key={index}>
              <Text size="sm">{item.path}</Text>
              <Group gap={4}>
                <Button size="compact-xs" onClick={() => command({ type: 'take', index })}>
                  Play now
                </Button>
                {[-1, 1].map((delta) => (
                  <Button
                    key={delta}
                    size="compact-xs"
                    variant="light"
                    disabled={!state.queue[index + delta]}
                    aria-label={delta < 0 ? 'Move up' : 'Move down'}
                    onClick={() => command({ type: 'move', index, delta })}
                  >
                    {delta < 0 ? '↑' : '↓'}
                  </Button>
                ))}
                <Button size="compact-xs" variant="subtle" onClick={() => command({ type: 'remove', index })}>
                  Remove
                </Button>
              </Group>
            </div>
          ))}
          {state.skips?.map((message, i) => (
            <Text key={i} c="orange" size="sm">
              {message}
            </Text>
          ))}
          {skipped > 0 && (
            <Button variant="subtle" onClick={() => command({ type: 'acknowledge' })}>
              Dismiss skipped items
            </Button>
          )}
        </Stack>
      </Modal>
    </>
  );
}
