import { Alert, Button, Loader, Stack, Text } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';
import { fieldLabel } from './proposalText';
import { reasonWords, recordingName, STATE_LABEL, useMetadataSummary } from './metadataText';

/** One file's lookup result in a few lines, for places outside the Metadata page. */
export function MatchSummary({
  fileId,
  onOpen,
}: {
  fileId: string;
  onOpen?: (fileId: string) => void;
}) {
  const summary = useMetadataSummary();
  const { data, error } = useQuery({
    queryKey: ['metadata-file', fileId],
    queryFn: () => api.metadataFile(fileId),
  });
  if (error) return <Alert color="red">Could not load the match. {error.message}</Alert>;
  if (!data || summary.isPending) return <Loader size="xs" />;
  if (!summary.data?.provider.enabled && data.state === 'not_looked_up') {
    return <Text size="sm">{STATE_LABEL.not_looked_up}</Text>;
  }
  const match = data.answers.match;
  const best = data.candidates.find((candidate) => !candidate.rejected);
  const locked = Object.entries(data.answers.fields)
    .filter(([, answer]) => answer.locked)
    .map(([field]) => fieldLabel(field));
  return (
    <Stack gap={4} align="flex-start" style={{ overflowWrap: 'anywhere' }}>
      <Text size="sm" fw={600}>
        {STATE_LABEL[data.state]}
      </Text>
      {data.state !== 'not_looked_up' && reasonWords(data.state, data.reason) && (
        <Text size="sm">{reasonWords(data.state, data.reason)}</Text>
      )}
      {match && (
        <Text size="sm">
          {match.recording_id === null
            ? 'You said none of these is right'
            : `Accepted: ${recordingName({
                artist: match.artist ?? '',
                title: match.title ?? '',
                version: null,
              })}`}
        </Text>
      )}
      {!match && best && <Text size="sm">Best candidate: {recordingName(best)}</Text>}
      {locked.length > 0 && <Text size="sm">Locked: {locked.join(', ')}</Text>}
      {data.looked_up_at && (
        <Text size="xs" c="dimmed">
          Looked up {new Date(data.looked_up_at).toLocaleString()}
        </Text>
      )}
      {onOpen && (
        <Button variant="light" size="compact-xs" onClick={() => onOpen(fileId)}>
          Open in Metadata
        </Button>
      )}
    </Stack>
  );
}
