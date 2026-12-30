import { useEffect, useRef, useState } from 'react';
import {
  Alert, Anchor, Button, Card, Group, Radio, Stack, Text, TextInput, Title,
} from '@mantine/core';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, type MatchField, type MetadataAnswer, type MetadataCandidate, type MetadataDetail,
  type TagField,
} from '../api';
import { CHANGED_SINCE_ANSWER, recordingName, REVIEW_KEYS } from './metadataText';
import { fieldLabel } from './proposalText';

/** The owner's answers about one track: giving them, seeing them and taking them back. */

const FIELDS: TagField[] = [
  'artist', 'title', 'album', 'album_artist', 'year', 'track_number', 'disc_number', 'genre', 'bpm',
  'musical_key', 'comment',
];

export const UNDO_NOTE = 'Proposals that rest on this stop counting now and go at the next simulation.';

type Step = MetadataAnswer | { undo: string } | { stillRight: string };

export interface Answering {
  busy: boolean;
  error: Error | null;
  answer: (answer: MetadataAnswer, done?: () => void) => void;
  undo: (id: string) => void;
  stillRight: (id: string) => void;
}

/** One mutation for every answer, so only the latest refusal is ever on screen. */
export function useAnswering(data: MetadataDetail): Answering {
  const client = useQueryClient();
  const fileId = data.file.file_id;
  const send = useMutation<MetadataDetail, Error, Step>({
    mutationFn: (step) => {
      if ('undo' in step) return api.undoAnswer(fileId, step.undo);
      if ('stillRight' in step) {
        return api.confirmAnswerAgain(fileId, step.stillRight, data.revision_id);
      }
      return api.answerMetadata(fileId, data.revision_id, step);
    },
    // A refusal usually means the file moved underneath the page, so both outcomes reload.
    onSettled: () =>
      Promise.all(
        [
          'metadata-file', 'metadata-files', 'metadata-summary', 'album-summary', 'albums',
          'cover-summary', 'covers', 'proposals', 'proposal-groups', 'proposal-summary', 'proposal',
          'file-projection', 'metadata-problems', 'metadata-problem-summary', 'audio-summary', 'audio-tracks',
          ...REVIEW_KEYS,
        ].map((key) => client.invalidateQueries({ queryKey: [key] })),
      ),
  });
  return {
    busy: send.isPending,
    error: send.error,
    answer: (answer, done) => send.mutate(answer, { onSuccess: done }),
    undo: (id) => send.mutate({ undo: id }),
    stillRight: (id) => send.mutate({ stillRight: id }),
  };
}

const when = (value: string) => new Date(value).toLocaleString();

/** What was chosen, when, and how to take it back. */
export function YourAnswer({
  data,
  answering,
  onOpenProposals,
}: {
  data: MetadataDetail;
  answering: Answering;
  onOpenProposals?: () => void;
}) {
  const { match, fields } = data.answers;
  const byRule = match !== null && match.id === null;
  const mine =
    (match !== null && !byRule) ||
    data.answers.rejected.length > 0 ||
    Object.keys(fields).length > 0;
  const answered = mine || byRule;
  // A rejected recording that a newer lookup did not return has no card to undo it from.
  const gone = data.answers.rejected.filter(
    (row) => !data.candidates.some((c) => c.recording_id === row.recording_id),
  );

  // Accept and "None of these" are pressed well below this card, so bring it into view.
  const card = useRef<HTMLDivElement>(null);
  const seen = useRef(match?.id);
  useEffect(() => {
    if (match && match.id !== seen.current) card.current?.scrollIntoView?.({ block: 'nearest' });
    seen.current = match?.id;
  }, [match]);

  return (
    <>
      {answering.error && <Alert color="red">{answering.error.message}</Alert>}
      {answered && (
        <Card ref={card} withBorder radius="md" padding="sm" role="status">
          <Stack gap="xs" align="flex-start">
            <Title order={5}>{mine ? 'Your answer' : 'Match'}</Title>
            {match && match.id === null && (
              <>
                <Text size="sm">
                  Accepted by {match.rule ? `your rule ${match.rule.name}` : 'a rule of yours'}.
                </Text>
                <Text size="sm">
                  {recordingName({
                    artist: match.artist ?? '',
                    title: match.title ?? '',
                    version: null,
                  })}
                </Text>
                <Text size="xs" c="dimmed">
                  To stop it for this track, choose &ldquo;Not this one&rdquo; or &ldquo;None of
                  these&rdquo;. Undoing that lets the rule apply again.
                </Text>
              </>
            )}
            {match && match.id !== null && (
              <>
                <Text size="sm">
                  {match.recording_id === null
                    ? 'You said none of these is right.'
                    : `You accepted ${recordingName({
                        artist: match.artist ?? '',
                        title: match.title ?? '',
                        version: null,
                      })}.`}
                </Text>
                {match.recording_id !== null && (
                  <Text size="sm">
                    {match.fields.length === 0
                      ? 'It proposes no change to your file.'
                      : match.fields
                          .map((row) => `${fieldLabel(row.field)}: ${row.value}`)
                          .join(', ')}
                  </Text>
                )}
                <Text size="xs" c="dimmed">
                  {when(match.decided_at)}
                </Text>
                {match.needs_look && <Text size="sm">{CHANGED_SINCE_ANSWER}</Text>}
                <Group gap="xs">
                  {match.needs_look && match.recording_id !== null && (
                    <Button
                      size="xs"
                      disabled={answering.busy}
                      onClick={() => match.id && answering.stillRight(match.id)}
                    >
                      Still right
                    </Button>
                  )}
                  <Button
                    size="xs"
                    variant="default"
                    disabled={answering.busy}
                    onClick={() => match.id && answering.undo(match.id)}
                  >
                    Undo
                  </Button>
                </Group>
              </>
            )}
            {FIELDS.map((field) => {
              const answer = fields[field];
              return (
                answer && (
                  <Text key={field} size="sm">
                    {fieldLabel(field)}: {answer.locked ? 'locked' : `you typed ${answer.value ?? ''}`}
                  </Text>
                )
              );
            })}
            {gone.map((row) => (
              <Group key={row.id} gap="xs">
                <Text size="sm">Not this one: {row.title ?? row.recording_id}</Text>
                <Button
                  size="compact-xs"
                  variant="default"
                  disabled={answering.busy}
                  onClick={() => answering.undo(row.id)}
                >
                  Undo
                </Button>
              </Group>
            ))}
            {onOpenProposals && (
              <Anchor component="button" type="button" size="sm" onClick={onOpenProposals}>
                Simulate to turn this into proposals
              </Anchor>
            )}
            {mine && (
              <Text size="xs" c="dimmed">
                Undo: {UNDO_NOTE}
              </Text>
            )}
          </Stack>
        </Card>
      )}
    </>
  );
}

type Choice = 'fill' | 'replace' | 'none';

export function AcceptForm({
  candidate,
  data,
  answering,
  onCancel,
}: {
  candidate: MetadataCandidate;
  data: MetadataDetail;
  answering: Answering;
  onCancel: () => void;
}) {
  const [picked, setPicked] = useState<Partial<Record<MatchField, Choice>>>({});
  const credits = useQuery({ queryKey: ['credit-format'], queryFn: api.creditFormat }).data;

  const rows = (['artist', 'title'] as const).map((field) => {
    const present = data.current[field];
    const offer = candidate.offer[field];
    const answer = data.answers.fields[field];
    let fixed: string | null = null;
    if (answer?.locked) fixed = 'Locked';
    else if (answer && !answer.needs_look) fixed = `You typed ${answer.value ?? ''}`;
    else if (offer.compared === 'same') fixed = 'Already the same';
    let options: [Choice, string][] = [['none', 'Keep mine'], ['replace', 'Replace']];
    // Filling a blank that an approved change already fills would conflict with it.
    if (!present && offer.approved !== null) {
      options = [['none', 'Keep the change you approved'], ['fill', 'Fill in']];
    }
    else if (!present) options = [['fill', 'Fill in'], ['none', 'Leave blank']];
    const choice: Choice = fixed === null ? (picked[field] ?? options[0]?.[0] ?? 'none') : 'none';
    return { field, present, offer, fixed, options, choice };
  });
  const fields: Partial<Record<MatchField, 'fill' | 'replace'>> = {};
  for (const row of rows) if (row.choice !== 'none') fields[row.field] = row.choice;

  return (
    <Stack gap="xs">
      {rows.map((row) => (
        <Stack key={row.field} gap={4}>
          <Text size="sm" fw={600}>
            {fieldLabel(row.field)}
          </Text>
          <Text size="xs">Yours: {row.present || <i>blank</i>}</Text>
          {!row.present && row.offer.approved !== null && (
            <Text size="xs">Approved: {row.offer.approved}</Text>
          )}
          <Text size="xs">MusicBrainz: {row.offer.value}</Text>
          {row.fixed === null ? (
            <Radio.Group
              aria-label={fieldLabel(row.field)}
              value={row.choice}
              onChange={(value) =>
                setPicked((now) => ({
                  ...now,
                  [row.field]: row.options.find(([key]) => key === value)?.[0],
                }))
              }
            >
              <Group gap="sm">
                {row.options.map(([value, label]) => (
                  <Radio key={value} value={value} label={label} />
                ))}
              </Group>
            </Radio.Group>
          ) : (
            <Text size="xs" c="dimmed">
              {row.fixed}
            </Text>
          )}
        </Stack>
      ))}
      {Object.keys(fields).length === 0 && (
        <Text size="sm">This records the match and proposes no change.</Text>
      )}
      {(candidate.artist_credit?.length ?? 0) > 1 && credits?.mode === 'feat_in_title' && (
        <Text size="sm">Guests are moved to the title when you simulate.</Text>
      )}
      {answering.error && <Alert color="red">{answering.error.message}</Alert>}
      <Group gap="xs">
        <Button
          size="xs"
          loading={answering.busy}
          onClick={() =>
            answering.answer(
              { answer: 'accept', recording_id: candidate.recording_id, fields },
              onCancel,
            )
          }
        >
          Accept
        </Button>
        <Button size="xs" variant="default" onClick={onCancel}>
          Cancel
        </Button>
      </Group>
    </Stack>
  );
}

export function YourValues({ data, answering }: { data: MetadataDetail; answering: Answering }) {
  return (
    <Stack gap="xs">
      <Title order={5}>Your values</Title>
      <Text size="xs" c="dimmed">
        Lock: never propose a change to this field. Undo: {UNDO_NOTE}
      </Text>
      {answering.error && <Alert color="red">{answering.error.message}</Alert>}
      {FIELDS.map((field) => (
        <FieldRow key={field} field={field} data={data} answering={answering} />
      ))}
    </Stack>
  );
}

const HINT: Partial<Record<TagField, string>> = {
  year: '1998 or 1998-05-21',
  track_number: '3 or 3/12',
  disc_number: '1 or 1/2',
};

function FieldRow({
  field,
  data,
  answering,
}: {
  field: TagField;
  data: MetadataDetail;
  answering: Answering;
}) {
  const [typed, setTyped] = useState<string | null>(null);
  const label = fieldLabel(field);
  const present = data.current[field];
  const answer = data.answers.fields[field];

  return (
    <Card withBorder radius="md" padding="xs" role="group" aria-label={label}>
      <Stack gap={4}>
        <Text size="xs" c="dimmed">
          {label}
        </Text>
        <Text size="sm" c={present ? undefined : 'dimmed'}>
          {present || 'not set'}
        </Text>
        {answer && (
          <Text size="sm">
            <b>{answer.locked ? 'Locked' : `You typed ${answer.value ?? ''}`}</b>
            <Text span size="xs" c="dimmed">
              {' '}
              {when(answer.decided_at)}
            </Text>
          </Text>
        )}
        {answer?.needs_look && <Text size="sm">{CHANGED_SINCE_ANSWER}</Text>}
        {typed === null ? (
          <Group gap="xs">
            {answer?.needs_look && (
              <Button
                size="compact-xs"
                disabled={answering.busy}
                onClick={() => answering.stillRight(answer.id)}
              >
                Still right
              </Button>
            )}
            <Button
              size="compact-xs"
              variant="light"
              aria-label={`Type a value for ${label}`}
              onClick={() => setTyped(answer?.value ?? present ?? '')}
            >
              Type a value
            </Button>
            {!answer?.locked && (
              <Button
                size="compact-xs"
                variant="light"
                aria-label={`Lock ${label}`}
                disabled={answering.busy}
                onClick={() => answering.answer({ answer: 'lock', field })}
              >
                Lock
              </Button>
            )}
            {answer && (
              <Button
                size="compact-xs"
                variant="default"
                aria-label={`Undo ${label}`}
                disabled={answering.busy}
                onClick={() => answering.undo(answer.id)}
              >
                Undo
              </Button>
            )}
          </Group>
        ) : (
          <form
            onSubmit={(event) => {
              event.preventDefault();
              answering.answer({ answer: 'value', field, value: typed }, () => setTyped(null));
            }}
          >
            <Group gap="xs" align="flex-end">
              <TextInput
                aria-label={`Value for ${label}`}
                placeholder={HINT[field]}
                value={typed}
                onChange={(event) => setTyped(event.currentTarget.value)}
                style={{ flex: 1, minWidth: 160 }}
                data-autofocus
                autoFocus
              />
              <Button type="submit" size="xs" loading={answering.busy} disabled={!typed.trim()}>
                Save
              </Button>
              <Button size="xs" variant="default" onClick={() => setTyped(null)}>
                Cancel
              </Button>
            </Group>
          </form>
        )}
      </Stack>
    </Card>
  );
}
