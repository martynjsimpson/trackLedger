import { useState } from 'react';
import {
  Alert, Button, Checkbox, Group, Loader, Modal, Pagination, Stack, Table, Text,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api, wasRefused, type MatchField } from '../api';
import { Counts } from './BulkDecisionModal';

const matches = (n: number) => `${n.toLocaleString()} ${n === 1 ? 'match' : 'matches'}`;

/** Accepting many matches at once: the exact count first, respelling only when ticked. */
export function AcceptDialog({
  search,
  onClose,
}: {
  /** The list's search; null while closed. */
  search: string | null;
  onClose: () => void;
}) {
  return (
    <Modal opened={search !== null} onClose={onClose} title="Accept matches" size="lg">
      {search !== null && <Body search={search} onClose={onClose} />}
    </Modal>
  );
}

function Body({ search, onClose }: { search: string; onClose: () => void }) {
  const client = useQueryClient();
  const [respell, setRespell] = useState<MatchField[]>([]);
  const preview = useQuery({
    queryKey: ['metadata-accept-preview', search, respell],
    queryFn: () => api.previewAccept(search, respell),
    placeholderData: (previous) => previous,
    // A stored preview is what Accept will do, so it is never silently remade.
    gcTime: 0,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const data = preview.data;
  const confirm = useMutation({
    mutationFn: ({ id, count }: { id: string; count: number }) => api.confirmAccept(id, count),
    onSettled: () =>
      Promise.all(
        ['metadata-summary', 'metadata-files', 'metadata-file'].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      ),
  });
  const toggle = (field: MatchField, on: boolean) => {
    confirm.reset();
    setRespell((now) => (on ? [...now, field] : now.filter((other) => other !== field)));
  };
  const result = confirm.data;
  const refused = wasRefused(confirm.error);

  if (result) {
    return (
      <Stack gap="md">
        <Alert color={result.skipped ? 'yellow' : 'teal'} title="Done">
          <Text size="sm">
            Accepted {matches(result.applied)}. Skipped {result.skipped.toLocaleString()}.
          </Text>
          <Counts rows={result.skips} />
        </Alert>
        <Group justify="flex-end">
          <Button onClick={onClose}>Close</Button>
        </Group>
      </Stack>
    );
  }

  return (
    <Stack gap="md" style={{ overflowWrap: 'anywhere' }}>
      <Text size="sm">
        This records which recording each track is. Your artist and title stay as they are
        {respell.length > 0 ? ', except where you tick below' : ''}.
      </Text>
      {data &&
        (['artist', 'title'] as const).map((field) => (
          <Checkbox
            key={field}
            checked={respell.includes(field)}
            onChange={(event) => toggle(field, event.currentTarget.checked)}
            label={`Use MusicBrainz's spelling of the ${field} where only capitals, accents or punctuation differ (${data.respelled[field].toLocaleString()})`}
          />
        ))}
      {preview.isFetching && <Loader size="sm" />}
      {preview.error && <Alert color="red">{preview.error.message}</Alert>}
      {data && !preview.isPlaceholderData && (
        <>
          <Text fw={600}>{matches(data.eligible)} will be accepted</Text>
          {data.exceptions.length > 0 && (
            <Alert color="yellow" title="Left as they are">
              <Counts rows={data.exceptions} />
            </Alert>
          )}
          {data.eligible > 0 && <Sample key={data.id} previewId={data.id} />}
        </>
      )}
      {confirm.error && refused && (
        <Alert color="red" title="Nothing was changed">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{confirm.error.message}</Text>
            <Button
              size="compact-sm"
              onClick={() => {
                confirm.reset();
                void preview.refetch();
              }}
            >
              Make a new preview
            </Button>
          </Stack>
        </Alert>
      )}
      {confirm.error && !refused && (
        // Confirming a preview twice returns the first result, so trying again is safe.
        <Alert color="yellow" title="The outcome is unknown">
          No answer arrived. Press Accept again to see the result. {confirm.error.message}
        </Alert>
      )}
      <Group justify="flex-end">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        {data && (
          <Button
            loading={confirm.isPending}
            disabled={preview.isFetching || data.eligible === 0 || refused}
            onClick={() => confirm.mutate({ id: data.id, count: data.eligible })}
          >
            Accept {matches(data.eligible)}
          </Button>
        )}
      </Group>
    </Stack>
  );
}

function Sample({ previewId }: { previewId: string }) {
  const [page, setPage] = useState(1);
  const { data, error } = useQuery({
    queryKey: ['metadata-accept-items', previewId, page],
    queryFn: () => api.acceptPreviewItems(previewId, page),
  });
  if (error) return <Alert color="red">{error.message}</Alert>;
  if (!data) return <Loader size="sm" />;
  return (
    <Stack gap="xs">
      <Table.ScrollContainer minWidth={260} mah={320}>
        <Table fz="xs" withTableBorder>
          <Table.Tbody>
            {data.items.map((row) => (
              <Table.Tr key={row.file_id}>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    {row.relative_path}
                  </Text>
                  <Change field="Artist" before={row.artist} after={row.new_artist} />
                  <Change field="Title" before={row.title} after={row.new_title} />
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {data.pages > 1 && (
        <Pagination
          size="sm"
          total={data.pages}
          value={page}
          onChange={setPage}
          getControlProps={(control) => ({ 'aria-label': control })}
        />
      )}
    </Stack>
  );
}

function Change({
  field,
  before,
  after,
}: {
  field: string;
  before: string | null;
  after: string | null;
}) {
  return (
    <Text size="xs">
      {field}: {before ?? <i>empty</i>}
      {after !== null && after !== before && (
        <>
          {' '}
          → <b>{after}</b>
        </>
      )}
    </Text>
  );
}
