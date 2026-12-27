import { useState } from 'react';
import { Alert, Card, Loader, NativeSelect, Pagination, Stack, Table, Tabs, Text } from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, type ActionType, type Batch } from '../api';
import { count } from './batchText';
import { ChangeSummary, fieldLabel, TYPE_LABEL } from './proposalText';

const WRAP = { overflowWrap: 'anywhere' } as const;

const kind = (type: ActionType, facet: string) =>
  type === 'set_tag_fields' ? `${TYPE_LABEL[type]} (${fieldLabel(facet)})` : TYPE_LABEL[type];

export function Pages({
  pages,
  page,
  onChange,
}: {
  pages: number;
  page: number;
  onChange: (page: number) => void;
}) {
  if (pages <= 1) return null;
  return (
    <Pagination
      size="sm"
      total={pages}
      value={page}
      onChange={onChange}
      getControlProps={(control) => ({ 'aria-label': control })}
    />
  );
}

/** What is in the batch, as single-column lists so long paths wrap on a phone. */
export function BatchContents({ batch }: { batch: Batch }) {
  return (
    <Card withBorder radius="md" padding="md">
      <Tabs defaultValue="operations" keepMounted={false}>
        <Tabs.List>
          <Tabs.Tab value="operations">Operations</Tabs.Tab>
          <Tabs.Tab value="files">Files</Tabs.Tab>
        </Tabs.List>
        <Tabs.Panel value="operations" pt="sm">
          <Operations id={batch.id} />
        </Tabs.Panel>
        <Tabs.Panel value="files" pt="sm">
          <Files id={batch.id} />
        </Tabs.Panel>
      </Tabs>
    </Card>
  );
}

function Operations({ id }: { id: string }) {
  const [type, setType] = useState<ActionType | ''>('');
  const [page, setPage] = useState(1);
  const rows = useQuery({
    queryKey: ['batch', 'operations', id, type, page],
    queryFn: () => api.batchOperations(id, type, page),
  });
  return (
    <Stack gap="xs">
      <NativeSelect
        label="Kind of change"
        value={type}
        onChange={(e) => {
          setType(e.currentTarget.value as ActionType | '');
          setPage(1);
        }}
        data={[
          { value: '', label: 'All kinds' },
          ...Object.entries(TYPE_LABEL).map(([value, label]) => ({ value, label })),
        ]}
      />
      {rows.isPending && <Loader size="sm" />}
      {rows.error && (
        <Alert color="red">
          Could not load the changes. {rows.error.message} Reload the page to try again.
        </Alert>
      )}
      {rows.data?.total === 0 && <Text size="sm">None of this kind. Choose another kind.</Text>}
      {rows.data && rows.data.total > 0 && (
        <Table>
          <Table.Tbody>
            {rows.data.operations.map((row) => (
              <Table.Tr key={row.position}>
                <Table.Td px={0}>
                  <Stack gap={2}>
                    <Text size="xs" fw={600}>
                      Change {row.position}: {kind(row.type, row.facet)}
                    </Text>
                    <Text size="sm" style={WRAP}>
                      {row.target_path}
                    </Text>
                    <ChangeSummary
                      type={row.type}
                      changes={row.changes}
                      keptPath={row.counterpart_path}
                    />
                    {row.runs_after.map((earlier) => (
                      <Text key={earlier.position} size="xs" style={WRAP}>
                        After: change {earlier.position}, {kind(earlier.type, earlier.facet)} on{' '}
                        {earlier.target_path}
                      </Text>
                    ))}
                  </Stack>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      )}
      {rows.data && <Pages pages={rows.data.pages} page={page} onChange={setPage} />}
    </Stack>
  );
}

function Files({ id }: { id: string }) {
  const [page, setPage] = useState(1);
  const rows = useQuery({
    queryKey: ['batch', 'files', id, page],
    queryFn: () => api.batchFiles(id, page),
  });
  return (
    <Stack gap="xs">
      {rows.isPending && <Loader size="sm" />}
      {rows.error && (
        <Alert color="red">
          Could not load the files. {rows.error.message} Reload the page to try again.
        </Alert>
      )}
      {rows.data && (
        <>
          <Text size="sm">{count(rows.data.total, 'affected file')}</Text>
          <Table>
            <Table.Tbody>
              {rows.data.files.map((row) => (
                <Table.Tr key={row.file_id}>
                  <Table.Td px={0}>
                    <Text size="sm" style={WRAP}>
                      {row.path}
                    </Text>
                    <Text size="xs" c="dimmed">
                      {count(row.count, 'change')}:{' '}
                      {row.types.map((type) => TYPE_LABEL[type]).join(', ')}
                    </Text>
                  </Table.Td>
                </Table.Tr>
              ))}
            </Table.Tbody>
          </Table>
          <Pages pages={rows.data.pages} page={page} onChange={setPage} />
        </>
      )}
    </Stack>
  );
}
