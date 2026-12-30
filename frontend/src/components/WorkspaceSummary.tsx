import { useEffect, useRef } from 'react';
import {
  Alert, Button, Card, Group, Loader, SimpleGrid, Stack, Table, Text, Title, UnstyledButton,
} from '@mantine/core';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, type Workspace, type WorkspaceFigure, type WorkspaceMeasure, type WorkspaceTarget,
} from '../api';

/**
 * Where the clean-up stands and what could be done next. Nothing here gates a
 * page or starts work: every figure and suggestion only opens a list.
 */

const WORKSPACE_JOBS = [
  'library_scan', 'duplicate_analysis', 'policy_simulation', 'move_planning',
  'audio_measurement',
];

const UNMEASURED: Record<Exclude<WorkspaceMeasure['state'], 'ok'>, string> = {
  not_analysed: 'Not checked yet',
  in_progress: 'Working it out…',
  unavailable: 'Not available yet',
};

/** A missing count is never shown as 0: not looked at and none found differ. */
function words({ state, count }: WorkspaceMeasure, unit?: WorkspaceFigure['unit']): string {
  if (count === null) return state === 'ok' ? 'Not available yet' : UNMEASURED[state];
  if (state !== 'ok' && state !== 'in_progress') return UNMEASURED[state];
  const counted = unit ? ` ${unit}${count === 1 ? '' : 's'}` : '';
  const updating = state === 'in_progress' ? ', updating' : '';
  return `${count.toLocaleString()}${counted}${updating}`;
}

type Open = ((target: WorkspaceTarget) => void) | undefined;

export function WorkspaceSummary({ onOpen }: { onOpen?: Open }) {
  const client = useQueryClient();
  const { data, error, isFetching } = useQuery({
    queryKey: ['workspace'],
    queryFn: api.workspace,
    // Working the figures out takes seconds on a large library, so there is no timer.
    refetchOnMount: 'always',
    refetchOnWindowFocus: false,
  });

  const jobs = useQuery({
    queryKey: ['jobs'],
    queryFn: api.jobs,
    select: (result) =>
      result.jobs
        .filter((job) => WORKSPACE_JOBS.includes(job.kind))
        .map((job) => `${job.job_id}:${job.state}`)
        .join(),
  });
  const seen = useRef(jobs.data);
  useEffect(() => {
    if (seen.current !== undefined && seen.current !== jobs.data) {
      void client.invalidateQueries({ queryKey: ['workspace'] });
    }
    seen.current = jobs.data;
  }, [jobs.data, client]);

  return (
    <Stack gap="lg">
      {error && (
        <Alert color="red" variant="light" title="Could not work out where things stand">
          {error.message}
        </Alert>
      )}
      {!data && !error && (
        <Group gap="xs">
          <Loader size="xs" />
          <Text size="sm">Working out where things stand…</Text>
        </Group>
      )}
      {data && (
        <>
          <NextStep workspace={data} onOpen={onOpen} />
          <Standing workspace={data} updating={isFetching} onOpen={onOpen} />
          <WhatIsLeft workspace={data} onOpen={onOpen} />
        </>
      )}
    </Stack>
  );
}

function Heading({ children }: { children: string }) {
  return (
    <Text size="sm" fw={600} c="dimmed" tt="uppercase">
      {children}
    </Text>
  );
}

function NextStep({ workspace, onOpen }: { workspace: Workspace; onOpen: Open }) {
  const { key, title, reason, opens } = workspace.next_step;
  return (
    <Stack gap="xs">
      <Heading>What to do next</Heading>
      <Card withBorder radius="md" padding="md">
        <Stack gap="xs" align="flex-start">
          <Title order={4}>{title}</Title>
          <Text size="sm">{reason}</Text>
          {key === 'scan' && <Text size="sm">Use Scan for changes above.</Text>}
          {opens && <Button onClick={() => onOpen?.(opens)}>Open</Button>}
          <Text size="xs" c="dimmed">
            This is a suggestion. You can do any of this in any order. {workspace.not_available}
          </Text>
        </Stack>
      </Card>
    </Stack>
  );
}

function Standing({
  workspace,
  updating,
  onOpen,
}: {
  workspace: Workspace;
  updating: boolean;
  onOpen: Open;
}) {
  return (
    <Stack gap="xs">
      <Group justify="space-between" gap="xs">
        <Heading>Where things stand</Heading>
        <Text size="xs" c="dimmed">
          As of {new Date(workspace.computed_at).toLocaleString()}
          {updating ? '. Updating…' : ''}
        </Text>
      </Group>
      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }} spacing="md">
        {workspace.states.map((state) => (
          <Card key={state.key} withBorder radius="md" padding="md">
            <Stack gap="sm">
              <Title order={5}>{state.label}</Title>
              {state.figures.map((figure) => (
                <Figure key={figure.key} figure={figure} onOpen={onOpen} />
              ))}
            </Stack>
          </Card>
        ))}
      </SimpleGrid>
    </Stack>
  );
}

function Figure({ figure, onOpen }: { figure: WorkspaceFigure; onOpen: Open }) {
  const { opens } = figure;
  const body = (
    <>
      <Text size="sm">{figure.label}</Text>
      <Text
        size={figure.count === null ? 'sm' : 'xl'}
        fw={figure.count === null ? undefined : 700}
        c={opens ? 'indigo.3' : 'dimmed'}
        td={opens ? 'underline' : undefined}
      >
        {words(figure, figure.unit)}
      </Text>
    </>
  );
  return (
    <div>
      {opens ? (
        <UnstyledButton w="100%" onClick={() => onOpen?.(opens)}>
          {body}
        </UnstyledButton>
      ) : (
        body
      )}
      {(figure.state === 'not_analysed' || figure.state === 'unavailable') && figure.detail && (
        <Text size="xs" c="dimmed">
          {figure.detail}
        </Text>
      )}
    </div>
  );
}

function WhatIsLeft({ workspace, onOpen }: { workspace: Workspace; onOpen: Open }) {
  const { issues, verified } = workspace;
  const cell = (measure: WorkspaceMeasure, label: string) => {
    const { opens } = measure;
    return opens ? (
      <Button
        variant="subtle"
        size="compact-sm"
        td="underline"
        aria-label={`${label}: ${words(measure)}`}
        onClick={() => onOpen?.(opens)}
      >
        {words(measure)}
      </Button>
    ) : (
      <Text size="sm" c="dimmed">
        {words(measure)}
      </Text>
    );
  };
  return (
    <Stack gap="xs">
      <Heading>What is left</Heading>
      <Card withBorder radius="md" padding="md">
        <Stack gap="xs">
          <Table.ScrollContainer minWidth={300}>
            <Table verticalSpacing={4} horizontalSpacing={6}>
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Issue</Table.Th>
                  <Table.Th>Now</Table.Th>
                  <Table.Th>With approved changes (projected)</Table.Th>
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {issues.map((issue) => (
                  <Table.Tr key={issue.key}>
                    <Table.Td>{issue.label}</Table.Td>
                    <Table.Td>{cell(issue.now, `${issue.label}, now`)}</Table.Td>
                    <Table.Td>{cell(issue.projected, `${issue.label}, projected`)}</Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </Table.ScrollContainer>
          {workspace.approved_in_projection === 0 && (
            <Text size="sm">
              You have not approved anything that counts yet, so these are the same.
            </Text>
          )}
        </Stack>
      </Card>
      <Card withBorder radius="md" padding="md">
        <Text size="sm" fw={600}>
          {verified.label}: {words(verified, verified.unit)}
        </Text>
        {verified.detail && (
          <Text size="sm" c="dimmed">
            {verified.detail}
          </Text>
        )}
      </Card>
    </Stack>
  );
}
