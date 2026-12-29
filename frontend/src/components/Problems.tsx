import { useEffect, useRef, useState } from 'react';
import {
  Alert, Button, Card, Group, Loader, Pagination, Stack, Switch, Table, Text, TextInput, Title,
  UnstyledButton,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, type ArtistRef, type CreditFormat, type ProblemKind, type ProblemView,
} from '../api';
import type { CatalogueTarget } from '../pages/CataloguePage';
import { filename } from '../playback/describe';
import { ProblemText } from './ProblemText';

/** What is wrong with the tags the files already have. */

const KINDS: Record<ProblemKind, string> = {
  placeholder: 'Stand-in values, such as "Track 01"',
  malformed: 'Damaged or impossible values',
  conflicting: 'Disagrees with the file name or a copy',
  spelled: 'Also spelled another way',
  credit: 'Featured artist unclear',
};

const VIEWS: Record<ProblemView, string> = { now: 'Now', approved: 'Once approved' };

const MISSING = [
  { key: 'missing_artist', label: 'artist' },
  { key: 'missing_title', label: 'title' },
  { key: 'missing_album', label: 'album' },
];

export function Problems({
  onOpen,
  onOpenArtist,
  onOpenProposals,
  onOpenCatalogue,
}: {
  onOpen: (fileId: string) => void;
  onOpenArtist?: (artist: ArtistRef) => void;
  onOpenProposals?: () => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
}) {
  const [shown, setShown] = useState<{ kind: ProblemKind; view: ProblemView } | null>(null);
  const summary = useQuery({ queryKey: ['metadata-problem-summary'], queryFn: api.problemSummary });
  const data = summary.data;

  return (
    <Stack gap="md">
      {summary.error && (
        <Alert color="red" title="Could not load the problems">
          {summary.error.message}
        </Alert>
      )}
      {summary.isPending && <Loader />}
      {data && !data.simulated_at && (
        <Group gap="xs">
          <Text size="sm">Run a simulation to check your tags.</Text>
          {onOpenProposals && (
            <Button size="compact-sm" variant="light" onClick={onOpenProposals}>
              Go to Proposals
            </Button>
          )}
        </Group>
      )}
      {data?.simulated_at && data.behind && (
        <Alert color="yellow">
          As of the simulation on {new Date(data.simulated_at).toLocaleString()}. Something has
          changed since.
        </Alert>
      )}
      {data && (
        <Card withBorder radius="md" padding={0}>
          <Table>
            <Table.Thead>
              <Table.Tr>
                <Table.Th>Problem</Table.Th>
                <Table.Th ta="right">{VIEWS.now}</Table.Th>
                <Table.Th ta="right">{VIEWS.approved}</Table.Th>
              </Table.Tr>
            </Table.Thead>
            <Table.Tbody>
              {/* Mounted only once the rest is here: these counts are slower. */}
              <Missing onOpenCatalogue={onOpenCatalogue} />
              {data.simulated_at &&
                (Object.keys(KINDS) as ProblemKind[]).map((kind) => (
                  <Table.Tr key={kind}>
                    <Table.Td>
                      <UnstyledButton fz="sm" onClick={() => setShown({ kind, view: 'now' })}>
                        {KINDS[kind]}
                      </UnstyledButton>
                    </Table.Td>
                    <Count
                      count={data.kinds[kind].now}
                      label={`${KINDS[kind]}, now: ${data.kinds[kind].now}`}
                      onOpen={() => setShown({ kind, view: 'now' })}
                    />
                    <Count
                      count={data.kinds[kind].once_approved}
                      label={`${KINDS[kind]}, once approved: ${data.kinds[kind].once_approved}`}
                      onOpen={() => setShown({ kind, view: 'approved' })}
                    />
                  </Table.Tr>
                ))}
            </Table.Tbody>
          </Table>
        </Card>
      )}
      {shown && (
        <Listed
          key={`${shown.kind}-${shown.view}`}
          kind={shown.kind}
          view={shown.view}
          onOpen={onOpen}
          onOpenArtist={onOpenArtist}
        />
      )}
      <Tidying onOpenProposals={onOpenProposals} />
    </Stack>
  );
}

function Count({ count, label, onOpen }: { count: number; label: string; onOpen?: () => void }) {
  return (
    <Table.Td ta="right">
      {onOpen ? (
        <Button variant="subtle" size="compact-sm" aria-label={label} onClick={onOpen}>
          {count.toLocaleString()}
        </Button>
      ) : (
        <Text size="sm">{count.toLocaleString()}</Text>
      )}
    </Table.Td>
  );
}

/** Missing values are counted live, and their lists are the Catalogue's own. */
function Missing({ onOpenCatalogue }: { onOpenCatalogue?: (target: CatalogueTarget) => void }) {
  const { data, error } = useQuery({ queryKey: ['projection'], queryFn: api.libraryProjection });
  if (!data) {
    return (
      <Table.Tr>
        <Table.Td colSpan={3}>
          {error ? (
            <Text size="sm" c="red">
              Could not count missing values. {error.message}
            </Text>
          ) : (
            <Loader size="xs" aria-label="Counting missing values" />
          )}
        </Table.Td>
      </Table.Tr>
    );
  }
  return MISSING.map(({ key, label }) => {
    const metric = data.metrics.find((row) => row.key === key);
    if (!metric) return null;
    const open = (view: CatalogueTarget['view']) =>
      onOpenCatalogue && (() => onOpenCatalogue({ issue: key, view }));
    return (
      <Table.Tr key={key}>
        <Table.Td>Missing {label}</Table.Td>
        <Count
          count={metric.observed}
          label={`Missing ${label}, now: ${metric.observed}`}
          onOpen={open('observed')}
        />
        <Count
          count={metric.approved}
          label={`Missing ${label}, once approved: ${metric.approved}`}
          onOpen={open('approved')}
        />
      </Table.Tr>
    );
  });
}

function Listed({
  kind,
  view,
  onOpen,
  onOpenArtist,
}: {
  kind: ProblemKind;
  view: ProblemView;
  onOpen: (fileId: string) => void;
  onOpenArtist?: (artist: ArtistRef) => void;
}) {
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const filter = { kind, view, search, page };
  const { data, error, isPending } = useQuery({
    queryKey: ['metadata-problems', filter],
    queryFn: () => api.problems(filter),
    placeholderData: (previous) => previous,
  });
  if (data && page > Math.max(1, data.pages)) setPage(Math.max(1, data.pages));
  // The table may be a screen above on a phone.
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    // Braces: Chrome returns a promise here, and React would call it when closing.
    heading.current?.scrollIntoView?.({ block: 'nearest' });
  }, []);

  return (
    <Stack gap="sm">
      <Title ref={heading} order={3}>
        {KINDS[kind]}: {VIEWS[view].toLowerCase()}
      </Title>
      <TextInput
        label="Search"
        value={search}
        onChange={(event) => {
          setSearch(event.currentTarget.value);
          setPage(1);
        }}
        maw={320}
      />
      {error && (
        <Alert color="red" title="Could not load the tracks">
          {error.message}
        </Alert>
      )}
      {isPending && <Loader />}
      {data && (
        <>
          <Text size="sm" c="dimmed">
            {data.total.toLocaleString()} {data.total === 1 ? 'track' : 'tracks'}
          </Text>
          <Card withBorder radius="md" padding={0}>
            <Table highlightOnHover style={{ overflowWrap: 'anywhere' }}>
              <Table.Tbody>
                {data.files.map((file) => (
                  <Table.Tr
                    key={file.file_id}
                    style={{ cursor: 'pointer' }}
                    onClick={() => onOpen(file.file_id)}
                  >
                    <Table.Td>
                      <Stack gap={4}>
                        {/* A button so the track can be opened from the keyboard. */}
                        <UnstyledButton fz="sm" fw={600}>
                          {file.artist ?? '—'} - {file.title ?? filename(file.relative_path)}
                        </UnstyledButton>
                        <Text size="xs" c="dimmed">
                          {file.relative_path}
                        </Text>
                        {file.problems.map((problem) => (
                          <ProblemText
                            key={problem.field}
                            problem={problem}
                            onOpenArtist={onOpenArtist}
                          />
                        ))}
                      </Stack>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
            {data.files.length === 0 && (
              <Text p="lg" c="dimmed" ta="center" size="sm">
                No tracks here.
              </Text>
            )}
          </Card>
          {data.pages > 1 && (
            <Group justify="center">
              <Pagination
                value={page}
                onChange={setPage}
                total={data.pages}
                siblings={1}
                getControlProps={(control) => ({ 'aria-label': control })}
              />
            </Group>
          )}
        </>
      )}
    </Stack>
  );
}

/** Whether simulations tidy featured artists and version labels. */
function Tidying({ onOpenProposals }: { onOpenProposals?: () => void }) {
  const client = useQueryClient();
  const { data, error } = useQuery({ queryKey: ['credit-format'], queryFn: api.creditFormat });
  const [confirming, setConfirming] = useState(false);
  const save = useMutation({
    mutationFn: ({ mode, version }: { mode: CreditFormat['mode']; version: number }) =>
      api.saveCreditFormat(mode, version),
    // A refusal means it changed elsewhere, so both outcomes reload.
    onSettled: () => {
      setConfirming(false);
      return Promise.all(
        ['credit-format', 'proposal-summary', 'proposals', 'projection', 'metadata-problem-summary']
          .map((key) => client.invalidateQueries({ queryKey: [key] })),
      );
    },
  });
  if (error) return <Alert color="red">{error.message}</Alert>;
  if (!data) return null;
  const change = (on: boolean) =>
    save.mutate({ mode: on ? 'feat_in_title' : 'keep', version: data.version });
  const resting = data.approvals_resting;

  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="xs" align="flex-start">
        <Title order={4}>Credit tidying</Title>
        <Switch
          label="Put featured artists in the title as (feat. Name), then the version in parentheses."
          checked={data.mode === 'feat_in_title'}
          disabled={save.isPending || confirming}
          onChange={(event) => {
            const on = event.currentTarget.checked;
            save.reset();
            if (!on && resting > 0) setConfirming(true);
            else change(on);
          }}
        />
        {confirming && (
          <Alert color="yellow">
            <Stack gap="xs" align="flex-start">
              <Text size="sm">
                {resting === 1
                  ? '1 approval of these changes will stop counting.'
                  : `${resting.toLocaleString()} approvals of these changes will stop counting.`}
              </Text>
              <Group gap="xs">
                <Button size="compact-sm" loading={save.isPending} onClick={() => change(false)}>
                  Turn off
                </Button>
                <Button size="compact-sm" variant="default" onClick={() => setConfirming(false)}>
                  Cancel
                </Button>
              </Group>
            </Stack>
          </Alert>
        )}
        {save.error && <Alert color="red">{save.error.message}</Alert>}
        {save.isSuccess && (
          <Group gap="xs">
            <Text size="sm">Simulate to update the proposals.</Text>
            {onOpenProposals && (
              <Button size="compact-sm" variant="light" onClick={onOpenProposals}>
                Go to Proposals
              </Button>
            )}
          </Group>
        )}
      </Stack>
    </Card>
  );
}
