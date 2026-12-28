import { useRef, useState } from 'react';
import { Button, Group, Modal, Stack, Text, Textarea } from '@mantine/core';
import type { JobFailure } from '../api';

/** A failed job's account of itself, shown as text that can be handed to someone else. */
export function JobFailureReport({
  failure,
  onClose,
}: {
  failure: JobFailure | null;
  onClose: () => void;
}) {
  return (
    <Modal opened={failure !== null} onClose={onClose} size="lg" title="What went wrong">
      {failure && <Report text={failure.text} />}
    </Modal>
  );
}

function Report({ text }: { text: string }) {
  const field = useRef<HTMLTextAreaElement>(null);
  const [copied, setCopied] = useState<boolean | null>(null);

  const copy = async () => {
    setCopied(null);
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      // Over plain http the browser offers no clipboard object, so copy the selection instead.
      field.current?.focus();
      field.current?.select();
      try {
        // Deprecated, and the only route without https.
        setCopied(document.execCommand('copy'));
      } catch {
        setCopied(false);
      }
    }
  };

  return (
    <Stack gap="sm">
      <Group gap="sm">
        <Button onClick={() => void copy()}>Copy</Button>
        <Text size="sm" role="status">
          {copied === true && 'Copied.'}
          {copied === false && 'Not copied. Select the text below and copy it yourself.'}
        </Text>
      </Group>
      <Textarea
        ref={field}
        aria-label="Failure details"
        value={text}
        readOnly
        autosize
        styles={{ input: { fontFamily: 'var(--mantine-font-family-monospace)' } }}
      />
    </Stack>
  );
}
