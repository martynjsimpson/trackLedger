import { useState } from 'react';
import {
  Alert, Button, Card, Group, List, Loader, NativeSelect, Pagination, Stack, Text, TextInput, Title,
  UnstyledButton,
} from '@mantine/core';
import { useDebouncedValue } from '@mantine/hooks';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, api, type PathClash, type PathPreview, type PathStatus } from '../api';
import { FileDetailDrawer } from './FileDetailDrawer';
import { PathTable, WRAP } from './NamingPaths';
import { STATUS_WORDS } from './namingText';
import { PlanMoves } from './PlanMoves';

const DIFFERS: Record<PathClash['differs_by'], string> = {
  nothing: '',
  case: 'The names differ only in capitals.',
  unicode: 'The names differ only in how accents are stored.',
};

const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;

export function NamingPreview({
  preview,
  savedVersion,
  earlierPattern,
  onPreviewAgain,
  cannotPreview,
  previewing,
  onOpenProposals,
  onOpenDuplicates,
  onOpenMetadata,
  initial,
}: {
  /** The tracks another page asked to see. */
  initial?: { status?: string | boolean; planned?: string | boolean };
  preview: PathPreview;
  savedVersion: number;
  /** The template being edited is not the one this preview used. */
  earlierPattern: boolean;
  onPreviewAgain: () => void;
  cannotPreview: boolean;
  previewing: boolean;
  onOpenProposals: () => void;
  onOpenDuplicates: () => void;
  onOpenMetadata?: (fileId: string) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  const { used, counts } = preview;
  const stale = earlierPattern || preview.changed_since.length > 0;

  return (
    <Stack gap="md">
      <Stack gap={4}>
        <Text size="sm">
          Uses your approved changes: {count(used.files_with_approved_changes, 'file')} with approved changes,
          and {used.set_aside.toLocaleString()} approved to be set aside{' '}
          {used.set_aside === 1 ? 'is' : 'are'} left out. Worked out{' '}
          {new Date(preview.created_at).toLocaleString()}.
        </Text>
        <Text size="sm" c="dimmed" style={WRAP}>
          Folder pattern: {preview.template.folder.pattern || 'none'}. Filename pattern:{' '}
          {preview.template.filename.pattern}
          {preview.saved_version === null ? ' (not saved when this was worked out).' : ''}
        </Text>
      </Stack>

      {used.approvals_not_counted > 0 && (
        <Alert color="yellow" title="Some approvals are not counted">
          <Group gap="xs">
            <Text size="sm">{count(used.approvals_not_counted, 'approval')} could not be used.</Text>
            <Button size="compact-sm" variant="light" onClick={onOpenProposals}>
              Go to Proposals
            </Button>
          </Group>
        </Alert>
      )}

      {stale && (
        <Alert color="yellow" title="This preview is out of date">
          <Stack gap="xs" align="flex-start">
            {earlierPattern && <Text size="sm">This preview is for an earlier version of the pattern.</Text>}
            {preview.changed_since.map((change) => (
              <Text key={change.code} size="sm">
                {change.message}
              </Text>
            ))}
            <Button size="compact-sm" loading={previewing} disabled={cannotPreview} onClick={onPreviewAgain}>
              Preview again
            </Button>
          </Stack>
        </Alert>
      )}

      <Stack gap={2}>
        <Text size="sm" fw={600}>
          {count(counts.tracks, 'track')}
        </Text>
        <Text size="sm">
          {(Object.keys(STATUS_WORDS) as PathStatus[])
            .map((status) => `${STATUS_WORDS[status]}: ${counts[status].toLocaleString()}`)
            .join('. ')}
          .
        </Text>
        <Text size="sm">
          {count(preview.other_files_staying, 'other file')}, such as artwork and playlists, would stay where{' '}
          {preview.other_files_staying === 1 ? 'it is' : 'they are'}.
        </Text>
      </Stack>

      <Clashes
        key={`clashes-${preview.id}`}
        preview={preview}
        onOpenFile={setOpen}
        onOpenDuplicates={onOpenDuplicates}
      />
      <Files
        key={`files-${preview.id}`}
        preview={preview}
        onOpenFile={setOpen}
        savedVersion={savedVersion}
        onOpenProposals={onOpenProposals}
        initialStatus={String(initial?.status ?? '')}
        initialUnplanned={initial?.planned === 'no'}
      />
      <FileDetailDrawer fileId={open} onClose={() => setOpen(null)} onOpenMetadata={onOpenMetadata} />
    </Stack>
  );
}

function Failed({ error, onRetry }: { error: Error; onRetry: () => void }) {
  const client = useQueryClient();
  const replaced = error instanceof ApiError && error.status === 404;
  return (
    <Alert color="red" title="Could not load this part of the preview">
      <Stack gap="xs" align="flex-start">
        <Text size="sm">{error.message}</Text>
        <Button
          size="compact-sm"
          variant="default"
          onClick={() => (replaced ? void client.invalidateQueries({ queryKey: ['naming-preview'] }) : onRetry())}
        >
          {replaced ? 'Show the newest preview' : 'Try again'}
        </Button>
      </Stack>
    </Alert>
  );
}

function Clashes({
  preview,
  onOpenFile,
  onOpenDuplicates,
}: {
  preview: PathPreview;
  onOpenFile: (id: string) => void;
  onOpenDuplicates: () => void;
}) {
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ['naming-clashes', preview.id, page],
    queryFn: () => api.previewClashes(preview.id, { page, page_size: 20 }),
    enabled: preview.clash_groups > 0,
    placeholderData: (previous) => previous,
  });

  if (preview.clash_groups === 0) {
    return <Text size="sm">No clashes found: no two files would end up with the same name.</Text>;
  }

  return (
    <Card withBorder radius="md" padding="md" style={{ borderColor: 'var(--mantine-color-red-7)' }}>
      <Stack gap="sm">
        <Title order={4} c="red">
          Blocking: {count(preview.clash_groups, 'clash', 'clashes')}
        </Title>
        <Text size="sm">
          TrackLedger will never overwrite a file or put two in one place, so these could not be moved.
        </Text>
        <Group gap="xs">
          <Text size="sm">
            If they are copies of one recording, settle them in Duplicates. Otherwise change the pattern, for
            example by adding {'{album}'}.
          </Text>
          <Button size="compact-sm" variant="light" onClick={onOpenDuplicates}>
            Go to Duplicates
          </Button>
        </Group>
        {list.isPending && <Loader size="sm" aria-label="Loading clashes" />}
        {list.error && <Failed error={list.error} onRetry={() => void list.refetch()} />}
        {list.data?.clashes.map((clash) => (
          <Card key={clash.position} withBorder radius="sm" padding="sm">
            <Stack gap={6}>
              <Text size="sm" fw={600}>
                {clash.message}
              </Text>
              {DIFFERS[clash.differs_by] && clash.kind !== 'folder_spelling' && (
                <Text size="sm">{DIFFERS[clash.differs_by]}</Text>
              )}
              <Text size="xs" c="dimmed" style={WRAP}>
                Where: {clash.place}
              </Text>
              <List size="xs" spacing={6}>
                {clash.members.map((member) => (
                  <List.Item key={member.file_id} style={WRAP}>
                    <UnstyledButton
                      onClick={() => onOpenFile(member.file_id)}
                      aria-label={`Details of ${member.current_path}`}
                    >
                      <Text size="xs" c="indigo.3" style={WRAP}>
                        {member.current_path}
                      </Text>
                    </UnstyledButton>
                    <Text size="xs">
                      {member.moves ? `Would be: ${member.projected_path ?? 'unknown'}` : 'Stays where it is'}
                    </Text>
                  </List.Item>
                ))}
              </List>
              {clash.member_count > clash.members.length && (
                <Text size="xs" c="dimmed">
                  And {(clash.member_count - clash.members.length).toLocaleString()} more.
                </Text>
              )}
            </Stack>
          </Card>
        ))}
        {list.data && list.data.pages > 1 && (
          <Pagination size="sm" siblings={0} total={list.data.pages} value={page} onChange={setPage} />
        )}
      </Stack>
    </Card>
  );
}

function Files({
  preview,
  onOpenFile,
  savedVersion,
  onOpenProposals,
  initialStatus,
  initialUnplanned,
}: {
  preview: PathPreview;
  onOpenFile: (id: string) => void;
  savedVersion: number;
  onOpenProposals: () => void;
  initialStatus: string;
  initialUnplanned: boolean;
}) {
  const [status, setStatus] = useState(initialStatus in STATUS_WORDS ? initialStatus : '');
  const [unplanned, setUnplanned] = useState(initialUnplanned);
  const [search, setSearch] = useState('');
  const [term] = useDebouncedValue(search, 250);
  const [page, setPage] = useState(1);
  const list = useQuery({
    queryKey: ['naming-files', preview.id, status, term, page, unplanned],
    queryFn: () => api.previewFiles(preview.id, {
      status, planned: unplanned ? 'no' : undefined, search: term, page, page_size: 50,
    }),
    // Keep the rows while paging only: under another filter they would be mislabelled.
    placeholderData: (previous, query) =>
      query?.queryKey[2] === status && query.queryKey[3] === term && query.queryKey[5] === unplanned
        ? previous
        : undefined,
  });

  return (
    <Stack gap="sm">
      <Title order={4}>Tracks</Title>
      {unplanned && (
        <Group gap="xs">
          <Text size="sm">Showing only: tracks with no move planned</Text>
          <Button
            size="compact-xs"
            variant="default"
            onClick={() => {
              setUnplanned(false);
              setPage(1);
            }}
          >
            All of these
          </Button>
        </Group>
      )}
      <Group gap="sm" align="flex-end">
        <NativeSelect
          size="xs"
          label="Result"
          value={status}
          data={[
            { value: '', label: 'All' },
            ...(Object.keys(STATUS_WORDS) as PathStatus[]).map((key) => ({ value: key, label: STATUS_WORDS[key] })),
          ]}
          onChange={(event) => {
            setStatus(event.currentTarget.value);
            setPage(1);
          }}
        />
        <TextInput
          size="xs"
          label="Search paths"
          maxLength={256}
          value={search}
          onChange={(event) => {
            setSearch(event.currentTarget.value);
            setPage(1);
          }}
        />
      </Group>
      {list.isPending && <Loader size="sm" aria-label="Loading tracks" />}
      {list.error && <Failed error={list.error} onRetry={() => void list.refetch()} />}
      {list.data && (
        <Card withBorder radius="md" padding={0}>
          {list.data.files.length > 0 ? (
            <PathTable
              fallbacks={preview.template.fallbacks}
              rows={list.data.files.map((file) => ({
                key: file.file_id,
                current: file.current_path,
                projected: file.projected_path,
                status: file.status,
                notes: file.notes,
                onOpen: () => onOpenFile(file.file_id),
              }))}
            />
          ) : (
            <Text p="lg" c="dimmed" ta="center" size="sm">
              No tracks match.
            </Text>
          )}
        </Card>
      )}
      {list.data && (
        <Group justify="space-between" gap="xs">
          <Text size="xs" c="dimmed">
            {count(list.data.total, 'track')}
          </Text>
          {list.data.pages > 1 && (
            <Pagination size="sm" siblings={0} total={list.data.pages} value={page} onChange={setPage} />
          )}
        </Group>
      )}
      <PlanMoves
        previewId={preview.id}
        search={search}
        savedVersion={savedVersion}
        onOpenProposals={onOpenProposals}
      />
    </Stack>
  );
}
