import {
  Alert, Anchor, Badge, Box, Button, Card, Group, Stack, Text, Title,
} from '@mantine/core';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { api, type Stage, type Workspace, type WorkspaceTarget } from '../api';
import { words } from './figureWords';

/**
 * The clean-up in order, and the one button to carry on. Which step is next is
 * the backend's answer; nothing here works it out.
 */

const STATE: Record<Stage['state'], { word: string; color: string }> = {
  done: { word: 'Done', color: 'teal' },
  left: { word: 'To do', color: 'yellow' },
  working: { word: 'Working', color: 'blue' },
  waiting: { word: 'Waiting', color: 'gray' },
  skipped: { word: 'Skipped', color: 'gray' },
};

export interface StageActions {
  onOpen?: (target: WorkspaceTarget) => void;
  onScan?: () => void;
  scanBusy?: boolean;
}

export function Stages({ workspace, ...actions }: { workspace: Workspace } & StageActions) {
  const next = workspace.next_step;
  return (
    <Stack gap="xs">
      <Text size="sm" fw={600} c="dimmed" tt="uppercase">
        Clean-up, step by step
      </Text>
      <NextStep workspace={workspace} {...actions} />
      <Card withBorder radius="md" padding="md">
        <Stack component="ol" gap="md" m={0} p={0} aria-label="Clean-up steps">
          {workspace.stages.map((stage) => (
            <Step
              key={stage.key}
              stage={stage}
              next={next.stage === stage.key}
              onOpen={actions.onOpen}
            />
          ))}
        </Stack>
      </Card>
    </Stack>
  );
}

function NextStep({
  workspace,
  onOpen,
  onScan,
  scanBusy,
}: { workspace: Workspace } & StageActions) {
  const { key, title, reason, opens } = workspace.next_step;
  return (
    <Card withBorder radius="md" padding="md" role="group" aria-label="Next step">
      <Stack gap="xs" align="flex-start">
        <Title order={4}>{title}</Title>
        <Text size="sm">{reason}</Text>
        {/* A scan is started rather than opened, so it names no page. */}
        {key === 'scan' ? (
          <Button loading={scanBusy} onClick={onScan}>
            Continue: scan for changes
          </Button>
        ) : (
          opens && <Button onClick={() => onOpen?.(opens)}>Continue</Button>
        )}
        <Text size="xs" c="dimmed">
          This is a suggestion. You can open any step in any order. {workspace.not_available}
        </Text>
      </Stack>
    </Card>
  );
}

/**
 * What a step lists: the counts above nothing, what keeps it open first. A count
 * nobody has taken is never a line of its own; why is said once for the step.
 */
function shown({ state, detail, figures }: Stage) {
  if (state === 'skipped') return { figures: [], reasons: [] };
  const counted = figures.filter((figure) => figure.count !== null && figure.count > 0);
  // A waiting or working step already says why it has no count yet.
  const unknown = state === 'waiting' || state === 'working'
    ? []
    : figures.filter((figure) => figure.count === null);
  // The step's own note covers a count that was never taken.
  const covered = !!detail && unknown.every((figure) => figure.state === 'not_analysed');
  const reasons = new Set([
    ...(covered
      ? []
      : unknown.map((figure) => figure.detail ?? `${figure.label}: ${words(figure)}`)),
    ...counted.flatMap((figure) => (figure.state !== 'ok' && figure.detail ? [figure.detail] : [])),
  ]);
  if (detail) reasons.delete(detail);
  return {
    figures: [...counted.filter((f) => f.keeps_open), ...counted.filter((f) => !f.keeps_open)],
    reasons: [...reasons],
  };
}

function Step({
  stage,
  next,
  onOpen,
}: {
  stage: Stage;
  next: boolean;
  onOpen?: (target: WorkspaceTarget) => void;
}) {
  const client = useQueryClient();
  const skip = useMutation({
    mutationFn: (skipped: boolean) => api.skipStage(stage.key, skipped),
    onSettled: () => client.invalidateQueries({ queryKey: ['workspace'] }),
  });
  const { opens } = stage;
  const skipped = stage.state === 'skipped';
  const { figures, reasons } = shown(stage);
  return (
    <Box
      component="li"
      aria-current={next ? 'step' : undefined}
      style={{ listStyle: 'none', overflowWrap: 'anywhere' }}
    >
      <Stack gap={4} align="flex-start">
        <Group gap="xs">
          <Text size="sm" fw={600} c={skipped ? 'dimmed' : undefined}>
            {stage.step}.
          </Text>
          {opens ? (
            <Anchor
              component="button"
              type="button"
              size="sm"
              fw={600}
              ta="left"
              c={skipped ? 'dimmed' : undefined}
              onClick={() => onOpen?.(opens)}
            >
              {stage.label}
            </Anchor>
          ) : (
            <Text size="sm" fw={600}>
              {stage.label}
            </Text>
          )}
          <Badge size="sm" variant={skipped ? 'outline' : 'light'} color={STATE[stage.state].color}>
            {STATE[stage.state].word}
          </Badge>
          {next && (
            <Badge size="sm" variant="filled">
              Next
            </Badge>
          )}
          {(stage.can_skip || skipped) && (
            <Button
              size="compact-xs"
              variant="subtle"
              color="gray"
              loading={skip.isPending}
              aria-label={`${skipped ? 'Bring back' : 'Skip'} ${stage.label}`}
              onClick={() => skip.mutate(!skipped)}
            >
              {skipped ? 'Bring back' : 'Skip'}
            </Button>
          )}
        </Group>
        {stage.state === 'waiting' && stage.waiting_for && (
          <Text size="sm">Waiting for {stage.waiting_for.what}.</Text>
        )}
        {!skipped && stage.detail && (
          <Text size="xs" c="dimmed">
            {stage.detail}
          </Text>
        )}
        {figures.map((figure) => {
          const target = figure.opens;
          const text = `${figure.label}: ${words(figure, figure.unit)}`;
          return target ? (
            <Anchor
              key={figure.key}
              component="button"
              type="button"
              size="sm"
              ta="left"
              onClick={() => onOpen?.(target)}
            >
              {text}
            </Anchor>
          ) : (
            <Text key={figure.key} size="sm">
              {text}
            </Text>
          );
        })}
        {reasons.map((reason) => (
          <Text key={reason} size="xs" c="dimmed">
            {reason}
          </Text>
        ))}
        {skip.error && <Alert color="red">{skip.error.message}</Alert>}
      </Stack>
    </Box>
  );
}
