import { useRef, useState } from 'react';
import {
  Alert, Box, Button, Checkbox, Group, Loader, Modal, Pagination, Stack, Table, Text,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, wasRefused, type AcceptPreview, type MatchField, type ReleaseField, type ReviewFilter,
} from '../api';
import { Counts } from './BulkDecisionModal';
import { CoverImage, dimensions } from './CoverImage';
import { REVIEW_KEYS, STRENGTH_LABEL } from './metadataText';
import { fieldLabel } from './proposalText';
import { RuleForm } from './RuleForm';

type Kind = 'match' | 'album' | 'cover';

const NOUN: Record<Kind, [string, string]> = {
  match: ['match', 'matches'],
  album: ['album', 'albums'],
  cover: ['cover', 'covers'],
};

const counted = (kind: Kind, n: number) =>
  `${n.toLocaleString()} ${NOUN[kind][n === 1 ? 0 : 1]}`;

/** Covers are added; matches and albums are accepted. */
const VERB: Record<Kind, { title: string; act: string; done: string }> = {
  match: { title: 'Accept matches', act: 'Accept', done: 'Accepted' },
  album: { title: 'Accept albums', act: 'Accept', done: 'Accepted' },
  cover: { title: 'Add covers', act: 'Add', done: 'Added' },
};

/** Accepting many at once: the exact count first, respelling only when ticked. */
export function AcceptDialog({
  kind = 'match',
  filter,
  onClose,
}: {
  kind?: Kind;
  /** The list's filters; null while closed. */
  filter: ReviewFilter | null;
  onClose: () => void;
}) {
  const [ruling, setRuling] = useState(false);
  const close = () => {
    setRuling(false);
    onClose();
  };
  const { title } = VERB[kind];
  return (
    <Modal opened={filter !== null} onClose={close} title={ruling ? 'New rule' : title} size="lg">
      {filter !== null && (
        <Body
          kind={kind}
          filter={filter}
          ruling={ruling}
          onRule={() => setRuling(true)}
          onClose={close}
        />
      )}
    </Modal>
  );
}

function Body({
  kind,
  filter,
  ruling,
  onRule,
  onClose,
}: {
  kind: Kind;
  filter: ReviewFilter;
  /** The accepting is done and a rule is being written from it. */
  ruling: boolean;
  onRule: () => void;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const [respell, setRespell] = useState<MatchField[]>([]);
  // Kept across previews, so a new one does not bring back a track that was left out.
  const omitted = useRef(new Set<string>());
  const previewKey = ['metadata-accept-preview', kind, filter, respell];
  const preview = useQuery({
    queryKey: previewKey,
    queryFn: async () => {
      const made = await api.previewAccept(filter, respell, kind);
      if (omitted.current.size === 0) return made;
      const counts = await api.leaveOut(made.id, [...omitted.current], true);
      return { ...made, eligible: counts.eligible, left_out: counts.left_out };
    },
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
    // Refused means the counts moved: fetch them again, with the same choices.
    onError: (error) => {
      if (wasRefused(error)) void preview.refetch();
    },
    onSettled: () =>
      Promise.all(
        [
          'metadata-summary', 'metadata-file', 'album-summary', 'albums', 'cover-summary',
          'covers', 'metadata-problems',
          'metadata-problem-summary', ...REVIEW_KEYS,
        ].map((key) => client.invalidateQueries({ queryKey: [key] })),
      ),
  });
  const leave = useMutation({
    mutationFn: ({ id, fileId, out }: { id: string; fileId: string; out: boolean }) =>
      api.leaveOut(id, [fileId], out),
    onSuccess: ({ eligible, left_out }, { id, fileId, out }) => {
      if (out) omitted.current.add(fileId);
      else omitted.current.delete(fileId);
      client.setQueryData<AcceptPreview>(previewKey, (now) => now && { ...now, eligible, left_out });
      return client.invalidateQueries({ queryKey: ['metadata-accept-items', id] });
    },
    onError: (error) => {
      if (wasRefused(error)) void preview.refetch();
    },
  });
  const toggle = (field: MatchField, on: boolean) => {
    confirm.reset();
    setRespell((now) => (on ? [...now, field] : now.filter((other) => other !== field)));
  };
  const result = confirm.data;
  const refused = wasRefused(confirm.error);

  if (ruling && data?.rule_suggestion) {
    return (
      <RuleForm
        initial={{ ...data.rule_suggestion, name: '' }}
        leftOut={result?.left_out}
        onClose={onClose}
      />
    );
  }

  if (result) {
    return (
      <Stack gap="md">
        <Alert color={result.skipped ? 'yellow' : 'teal'} title="Done">
          <Text size="sm">
            {VERB[kind].done} {counted(kind, result.applied)}. Skipped {result.skipped.toLocaleString()}.
            {!!result.left_out && ` Left out ${result.left_out.toLocaleString()}.`}
          </Text>
          <Counts rows={result.skips} />
        </Alert>
        <Group justify="flex-end">
          {data?.rule_suggestion && (
            <Button variant="light" onClick={onRule}>
              Do the same for tracks found later
            </Button>
          )}
          <Button onClick={onClose}>Close</Button>
        </Group>
      </Stack>
    );
  }

  return (
    <Stack gap="md" style={{ overflowWrap: 'anywhere' }}>
      <Text size="sm">
        {kind === 'album' &&
          'Fills in album, album artist, year, track and disc number together. No other value is replaced.'}
        {kind === 'cover' &&
          'Adds a front cover to tracks that have no picture. No existing picture is replaced. Each becomes a proposal for you to approve.'}
        {kind === 'match' &&
          `This records which recording each track is. Your artist and title stay as they are${
            respell.length > 0 ? ', except where you tick below' : ''
          }.`}
      </Text>
      {data &&
        kind === 'match' &&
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
          <Text fw={600}>
            {counted(kind, data.eligible)} will be {VERB[kind].done.toLowerCase()}
          </Text>
          {data.left_out > 0 && (
            <Text size="sm">{data.left_out.toLocaleString()} left out by you.</Text>
          )}
          {data.exceptions.length > 0 && (
            <Alert color="yellow" title="Left as they are">
              <Counts rows={data.exceptions} />
            </Alert>
          )}
          {(data.eligible > 0 || data.left_out > 0) && (
            <Sample
              key={data.id}
              kind={kind}
              previewId={data.id}
              busy={leave.isPending || confirm.isPending}
              onLeaveOut={(fileId, out) => {
                confirm.reset();
                leave.mutate({ id: data.id, fileId, out });
              }}
            />
          )}
          {leave.error && <Alert color="red">{leave.error.message}</Alert>}
        </>
      )}
      {confirm.error && refused && (
        <Alert color="red" title="Nothing was changed">
          {confirm.error.message} Check the numbers and {VERB[kind].act.toLowerCase()} again.
        </Alert>
      )}
      {confirm.error && !refused && (
        // Confirming a preview twice returns the first result, so trying again is safe.
        <Alert color="yellow" title="The outcome is unknown">
          No answer arrived. Press {VERB[kind].act} again to see the result. {confirm.error.message}
        </Alert>
      )}
      <Text size="xs" c="dimmed">
        {kind !== 'cover' && 'Ambiguous tracks are never included. '}Nothing here changes a file.
      </Text>
      <Group justify="flex-end">
        <Button variant="default" onClick={onClose}>
          Cancel
        </Button>
        {data && (
          <Button
            loading={confirm.isPending}
            disabled={preview.isFetching || leave.isPending || data.eligible === 0}
            onClick={() => confirm.mutate({ id: data.id, count: data.eligible })}
          >
            {VERB[kind].act} {counted(kind, data.eligible)}
          </Button>
        )}
      </Group>
    </Stack>
  );
}

const RELEASE_FIELDS: ReleaseField[] = ['album_artist', 'year', 'track_number', 'disc_number'];

const changed = (before: string | null, after: string | null) =>
  after !== null && after !== before;

/** A match preview shows a mixed sample first; an album preview only its list. */
async function sampleRows(kind: Kind, previewId: string, all: boolean, page: number) {
  if (kind === 'cover') {
    const found = await api.coverPreviewItems(previewId, page);
    return {
      pages: found.pages,
      rows: found.items.map((row) => ({
        id: row.file_id,
        path: row.relative_path,
        leftOut: row.left_out,
        changes: (
          <Group gap="xs" wrap="nowrap">
            <CoverImage
              sha={row.cover.asset_sha256}
              alt={`Front cover of ${row.release.title}`}
              size={56}
            />
            <Text size="xs">
              {row.release.title}, {dimensions(row.cover)}
            </Text>
          </Group>
        ),
      })),
    };
  }
  if (kind === 'album') {
    const found = await api.albumPreviewItems(previewId, page);
    return {
      pages: found.pages,
      rows: found.items.map((row) => ({
        id: row.file_id,
        path: row.relative_path,
        leftOut: false,
        changes: (
          <>
            <Change field="Album" before={row.album} after={row.release.title} />
            {RELEASE_FIELDS.map((field) => {
              // A value the file already has is not replaced here.
              const { value, compared } = row.release.offer[field];
              return (
                compared === 'blank' && (
                  <Text key={field} size="xs">
                    {fieldLabel(field)}: <b>{value}</b>
                  </Text>
                )
              );
            })}
          </>
        ),
      })),
    };
  }
  const found = all
    ? await api.acceptPreviewItems(previewId, page)
    : await api.acceptPreviewSample(previewId, page);
  return {
    pages: found.pages,
    rows: found.items.map((row) => ({
      id: row.file_id,
      path: row.relative_path,
      leftOut: row.left_out,
      changes: (
        <>
          <Change field="Artist" before={row.artist} after={row.new_artist} />
          <Change field="Title" before={row.title} after={row.new_title} />
          <Text size="xs" c="dimmed">
            {STRENGTH_LABEL[row.strength]}
            {!changed(row.artist, row.new_artist) &&
              !changed(row.title, row.new_title) &&
              '. Nothing changes.'}
          </Text>
        </>
      ),
    })),
  };
}

function Sample({
  kind,
  previewId,
  busy,
  onLeaveOut,
}: {
  kind: Kind;
  previewId: string;
  busy: boolean;
  onLeaveOut: (fileId: string, out: boolean) => void;
}) {
  const [all, setAll] = useState(false);
  const [page, setPage] = useState(1);
  const { data, error } = useQuery({
    queryKey: ['metadata-accept-items', previewId, all, page],
    queryFn: () => sampleRows(kind, previewId, all, page),
    placeholderData: (previous) => previous,
  });
  if (error) return <Alert color="red">{error.message}</Alert>;
  if (!data) return <Loader size="sm" />;
  // Only matches have a mixed sample; a match or a cover can be left out.
  const sample = kind === 'match' && !all;
  return (
    <Stack gap="xs">
      {kind === 'match' && (
        <Group justify="space-between" gap="xs">
          <Text size="sm">{all ? 'All of them' : 'A sample to check'}</Text>
          <Group gap="xs">
            {sample && data.pages > 1 && (
              <Button
                size="compact-xs"
                variant="light"
                onClick={() => setPage((page % data.pages) + 1)}
              >
                Show others
              </Button>
            )}
            <Button
              size="compact-xs"
              variant="subtle"
              onClick={() => {
                setAll(!all);
                setPage(1);
              }}
            >
              {all ? 'Show a sample' : 'Show all'}
            </Button>
          </Group>
        </Group>
      )}
      <Table.ScrollContainer minWidth={260} mah={320}>
        <Table fz="xs" withTableBorder>
          <Table.Tbody>
            {data.rows.map((row) => (
              <Table.Tr key={row.id}>
                <Table.Td>
                  <Text size="xs" c="dimmed">
                    {row.path}
                  </Text>
                  <Box opacity={row.leftOut ? 0.5 : 1}>{row.changes}</Box>
                  {kind !== 'album' && (
                    <Button
                      size="compact-xs"
                      variant="default"
                      disabled={busy}
                      onClick={() => onLeaveOut(row.id, !row.leftOut)}
                    >
                      {row.leftOut ? 'Put back' : 'Leave out'}
                    </Button>
                  )}
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
      </Table.ScrollContainer>
      {!sample && data.pages > 1 && (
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
      {changed(before, after) && (
        <>
          {' '}
          → <b>{after}</b>
        </>
      )}
    </Text>
  );
}
