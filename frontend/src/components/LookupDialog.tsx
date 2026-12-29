import { Alert, Button, Group, Loader, Modal, Stack, Text } from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type LookupPreview, type LookupRequest } from '../api';
import { aboutTime, duration } from './metadataText';

/** Says what a lookup would cost before it is started. */
export function LookupDialog({
  request,
  onClose,
}: {
  request: LookupRequest | null;
  onClose: () => void;
}) {
  return (
    <Modal
      opened={request !== null}
      onClose={onClose}
      title={request?.question === 'album' ? 'Find albums' : 'Look up on MusicBrainz'}
    >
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
      {data && data.files > 0 && request.question === 'album' && <AlbumCost cost={data} />}
      {data && data.files > 0 && request.question !== 'album' && (
        <Text size="sm">
          {data.files.toLocaleString()} {data.files === 1 ? 'track' : 'tracks'},{' '}
          {aboutTime(data.seconds)}. MusicBrainz allows one question a second, and tracks that ask
          the same question share one. Scans and analyses can run meanwhile.
        </Text>
      )}
      {data && data.files > 0 && request.question !== 'album' && data.sound && (
        <SoundNote unanalysed={data.sound.unanalysed} />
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

function SoundNote({ unanalysed }: { unanalysed: number }) {
  return (
    <>
      <Text size="sm">
        Tracks MusicBrainz cannot settle are then identified by sound, which takes longer.
      </Text>
      {unanalysed > 0 && (
        <Text size="sm">
          {unanalysed === 1
            ? '1 track has not been analysed, so it cannot be identified by sound.'
            : `${unanalysed.toLocaleString()} tracks have not been analysed, so they cannot be identified by sound.`}
        </Text>
      )}
    </>
  );
}

function AlbumCost({ cost }: { cost: LookupPreview }) {
  const { files, no_request: free, seconds } = cost;
  const asked = files - free;
  return (
    <>
      <Text size="sm">
        {files.toLocaleString()} {files === 1 ? 'track' : 'tracks'}. {free.toLocaleString()}{' '}
        {free === 1 ? 'needs' : 'need'} no request.
        {asked > 0 &&
          ` ${asked.toLocaleString()} ${asked === 1 ? 'needs' : 'need'} at least one: at least ${duration(seconds)}, and longer while MusicBrainz is busy.`}
      </Text>
      <Text size="sm">You can stop at any time; what is found is kept.</Text>
    </>
  );
}
