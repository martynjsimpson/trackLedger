import {
  Alert, Button, Card, Group, Loader, SimpleGrid, Stack, Table, Text, Title, UnstyledButton,
} from '@mantine/core';
import type { Workspace, WorkspaceFigure, WorkspaceMeasure, WorkspaceTarget } from '../api';
import { words } from './figureWords';
import { type StageActions, Stages } from './Stages';
import { useWorkspace } from './useWorkspace';

/**
 * The clean-up steps and where things stand. Nothing here gates a page: every
 * figure and step only opens a list, and only the scan button starts work.
 */

type Open = ((target: WorkspaceTarget) => void) | undefined;

export function WorkspaceSummary({ onOpen, onScan, scanBusy }: StageActions) {
  const { data, error, isFetching } = useWorkspace();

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
          <Stages workspace={data} onOpen={onOpen} onScan={onScan} scanBusy={scanBusy} />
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
