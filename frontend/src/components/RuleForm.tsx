import { useState } from 'react';
import {
  Alert, Button, Checkbox, Group, Loader, NativeSelect, Stack, Text, TextInput,
} from '@mantine/core';
import { useDebouncedValue } from '@mantine/hooks';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, ApiError, type RuleDraft, type RuleKind, type Strength, type TagField,
} from '../api';
import { REVIEW_KEYS, STRENGTH_LABEL } from './metadataText';
import { fieldLabel } from './proposalText';

/** Naming, previewing and saving one rule. Nothing is saved without its name and "Save rule". */

const KINDS: Record<RuleKind, string> = {
  accept_match: 'Accept matches',
  accept_album: 'Accept clear albums',
  keep_value: 'Keep the values already in a field',
};

const FIELDS: TagField[] = [
  'artist', 'title', 'album', 'album_artist', 'year', 'track_number', 'disc_number', 'genre', 'bpm',
  'musical_key', 'comment',
];

// A match with an artist that only partly agrees cannot be accepted by a rule.
const STRENGTHS: Strength[] = ['named', 'agrees'];

export type RuleStart = RuleDraft & { name: string; rule_key?: string };

export function RuleForm({
  initial,
  leftOut = 0,
  onClose,
}: {
  initial: RuleStart;
  /** Tracks the owner left out of the acceptance this rule follows. */
  leftOut?: number;
  onClose: () => void;
}) {
  const client = useQueryClient();
  const [name, setName] = useState(initial.name);
  const [kind, setKind] = useState(initial.kind);
  const [folder, setFolder] = useState(initial.folder ?? '');
  const [strengths, setStrengths] = useState(initial.settings.strengths ?? STRENGTHS);
  const [respell, setRespell] = useState(initial.settings.respell ?? []);
  const [field, setField] = useState<TagField>(initial.settings.field ?? 'genre');
  const [typed] = useDebouncedValue(folder, 300);

  const ruleKey = initial.rule_key;
  const settings =
    kind === 'accept_match' ? { strengths, respell } : kind === 'keep_value' ? { field } : {};
  const draft = { kind, folder: typed.trim() || null, settings };
  const valid = kind !== 'accept_match' || strengths.length > 0;
  const preview = useQuery({
    queryKey: ['metadata-rule-preview', ruleKey, draft],
    queryFn: () => api.previewRule({ ...draft, rule_key: ruleKey }),
    enabled: valid,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const save = useMutation({
    mutationFn: (digest: string) =>
      api.saveRule(ruleKey, { ...draft, name: name.trim(), digest }),
    onSuccess: () =>
      Promise.all(REVIEW_KEYS.map((key) => client.invalidateQueries({ queryKey: [key] }))),
    onError: (error) => {
      if (error instanceof ApiError && error.batch?.code === 'tracks_changed') void preview.refetch();
    },
  });
  const edit = (change: () => void) => {
    save.reset();
    change();
  };

  if (save.data) {
    return (
      <Stack gap="md">
        <Alert color="teal" title={`Saved ${save.data.name}`}>
          This applies at the next lookup or simulation. Changes still need your approval.
        </Alert>
        <Group justify="flex-end">
          <Button onClick={onClose}>Close</Button>
        </Group>
      </Stack>
    );
  }

  const data = valid && folder === typed ? preview.data : undefined;
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        if (data && name.trim()) save.mutate(data.digest);
      }}
    >
      <Stack gap="sm" style={{ overflowWrap: 'anywhere' }}>
        <TextInput
          label="Name"
          value={name}
          maxLength={80}
          required
          onChange={(event) => {
            const value = event.currentTarget.value;
            edit(() => setName(value));
          }}
        />
        <NativeSelect
          label="What it does"
          value={kind}
          onChange={(event) => {
            const value = event.currentTarget.value as RuleKind;
            edit(() => setKind(value));
          }}
          data={Object.entries(KINDS).map(([value, label]) => ({ value, label }))}
        />
        {kind === 'accept_match' && (
          <>
            <Checkbox.Group
              label="Which matches"
              value={strengths}
              onChange={(value) => edit(() => setStrengths(value))}
              error={valid ? undefined : 'Choose at least one.'}
            >
              <Stack gap="xs" mt={4}>
                {STRENGTHS.map((value) => (
                  <Checkbox key={value} value={value} label={STRENGTH_LABEL[value]} />
                ))}
              </Stack>
            </Checkbox.Group>
            <Checkbox.Group
              label="Use MusicBrainz's spelling where only capitals, accents or punctuation differ"
              value={respell}
              onChange={(value) => edit(() => setRespell(value))}
            >
              <Group gap="md" mt={4}>
                <Checkbox value="artist" label="Artist" />
                <Checkbox value="title" label="Title" />
              </Group>
            </Checkbox.Group>
          </>
        )}
        {kind === 'keep_value' && (
          <NativeSelect
            label="Field"
            value={field}
            onChange={(event) => {
              const value = event.currentTarget.value as TagField;
              edit(() => setField(value));
            }}
            data={FIELDS.map((value) => ({ value, label: fieldLabel(value) }))}
          />
        )}
        <TextInput
          label="Only in this folder"
          description="Leave empty for the whole library."
          placeholder="House"
          value={folder}
          onChange={(event) => {
            const value = event.currentTarget.value;
            edit(() => setFolder(value));
          }}
        />
        {preview.error && <Alert color="red">{preview.error.message}</Alert>}
        {valid && !data && !preview.error && <Loader size="sm" />}
        {data && (
          <Stack gap={2} role="status">
            <Text size="sm" fw={600}>
              {data.sentence}
            </Text>
            <Text size="sm">
              Covers {data.covers.toLocaleString()} {data.covers === 1 ? 'track' : 'tracks'} now.
            </Text>
            {leftOut > 0 && kind === 'accept_match' && (
              <Text size="sm">
                This also accepts the {leftOut === 1 ? 'track' : `${leftOut.toLocaleString()} tracks`}{' '}
                you left out.
              </Text>
            )}
            {data.approvals_ending > 0 && (
              <Text size="sm">
                {data.approvals_ending.toLocaleString()}{' '}
                {data.approvals_ending === 1 ? 'approval stops' : 'approvals stop'} counting.
              </Text>
            )}
          </Stack>
        )}
        {save.error && <Alert color="red">{save.error.message}</Alert>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" loading={save.isPending} disabled={!data || !name.trim()}>
            Save rule
          </Button>
        </Group>
      </Stack>
    </form>
  );
}
