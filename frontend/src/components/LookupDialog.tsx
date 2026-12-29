import { Alert, Button, Group, Loader, Modal, Stack, Text } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type LookupRequest } from '../api';
import { aboutTime } from './metadataText';

/** Says what a lookup would cost before it is started. */
export function LookupDialog({
  request,
  onClose,
}: {
  request: LookupRequest | null;
  onClose: () => void;
}) {
  return (
    <Modal opened={request !== null} onClose={onClose} title="Look up on MusicBrainz">
      {request && <Body request={request} onClose={onClose} />}
    </Modal>
  );
}

function Body({ request, onClose }: { request: LookupRequest; onClose: () => void }) {
  const client = useQueryClient();
  const preview = useQuery({
    queryKey: ['metadata-preview', request],
    queryFn: () => api.previewLookup(request),
    // A stale count must not be offered as what Start would do.
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const start = useMutation({
    mutationFn: () => api.startLookup(request),
    onSuccess: onClose,
    // A refusal usually means the page is behind: off, or already running.
    onSettled: () => client.invalidateQueries({ queryKey: ['metadata-summary'] }),
  });
  const data = preview.data;
  const error = preview.error ?? start.error;

  return (
    <Stack gap="md">
      {preview.isPending && (
        <Group gap="xs">
          <Loader size="xs" />
          <Text size="sm">Counting the tracks…</Text>
        </Group>
      )}
      {data && data.files > 0 && (
        <Text size="sm">
          {data.files.toLocaleString()} {data.files === 1 ? 'track' : 'tracks'},{' '}
          {aboutTime(data.seconds)}. MusicBrainz allows one question a second, and tracks that ask
          the same question share one. Scans and analyses can run meanwhile.
        </Text>
      )}
      {data && data.files === 0 && <Text size="sm">There is nothing to look up.</Text>}
      {data && data.skipped > 0 && (
        <Text size="sm" c="dimmed">
          {data.skipped.toLocaleString()} skipped: missing, not a supported audio format, or
          approved for removal.
        </Text>
      )}
      {error && <Alert color="red">{error.message}</Alert>}
      <Group justify="flex-end">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        <Button
          loading={start.isPending}
          disabled={!data || data.files === 0}
          onClick={() => start.mutate()}
        >
          Start
        </Button>
      </Group>
    </Stack>
  );
}
