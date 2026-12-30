import { useState } from 'react';
import { Alert, Button, Card, Group, Loader, Stack, Text, Title } from '@mantine/core';
import { useDebouncedValue } from '@mantine/hooks';
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ApiError, api, type PathTemplate, type SavedNaming, type WorkspaceTarget,
} from '../api';
import { NamingEditor, optionProblems } from '../components/NamingEditor';
import { PathTable } from '../components/NamingPaths';
import { NamingPreview } from '../components/NamingPreview';
import { cleanTemplate, sameTemplate, startingTemplate, type NamingDraft } from '../components/namingText';
import { PageIntro } from '../components/PageIntro';

interface Props {
  /** What another page asked to be shown first. */
  initial?: WorkspaceTarget['filters'];
  draft: NamingDraft | null;
  onDraft: (next: NamingDraft | null | ((current: NamingDraft | null) => NamingDraft | null)) => void;
  onOpenProposals: () => void;
  onOpenDuplicates: () => void;
  onOpenMetadata?: (fileId: string) => void;
}

/** The request may have reached the server and finished without its answer reaching us. */
function mayHaveFinished(error: unknown): boolean {
  return !(error instanceof ApiError) || [408, 502, 504].includes(error.status);
}

function refusedAs(error: unknown, code: string): boolean {
  return error instanceof ApiError && error.batch?.code === code;
}

export function NamingPage(props: Props) {
  const saved = useQuery({ queryKey: ['naming-template'], queryFn: api.namingTemplate });

  return (
    <Stack gap="lg">
      <Stack gap={2}>
        <Title order={2}>Naming</Title>
        <PageIntro page="naming" />
      </Stack>
      <Alert color="blue">
        TrackLedger has not renamed or moved anything, and cannot do so yet. You can plan moves here
        and approve them in Proposals.
      </Alert>
      {saved.isPending && <Loader size="sm" aria-label="Loading the template" />}
      {saved.error && (
        <Alert color="red" title="Could not load the template">
          <Stack gap="xs" align="flex-start">
            <Text size="sm">{saved.error.message}</Text>
            <Button size="compact-sm" variant="default" onClick={() => void saved.refetch()}>
              Try again
            </Button>
          </Stack>
        </Alert>
      )}
      {saved.data && <Workbench {...props} saved={saved.data} />}
    </Stack>
  );
}

function Workbench({ saved, draft, onDraft, onOpenProposals, onOpenDuplicates, onOpenMetadata, initial }: Props & { saved: SavedNaming }) {
  const client = useQueryClient();
  const [justSaved, setJustSaved] = useState(false);
  const base = startingTemplate(saved);
  const template = draft?.template ?? base;
  const unsaved = draft !== null && !sameTemplate(draft.template, base);
  const neverSaved = saved.saved_at === null;
  const version = draft?.version ?? saved.version;

  const sending = JSON.stringify(cleanTemplate(template));
  const [settled] = useDebouncedValue(sending, 250);
  // Keyed by the template, so a late reply to an older one cannot replace a newer result.
  const check = useQuery({
    queryKey: ['naming-check', settled],
    queryFn: () => api.checkTemplate(JSON.parse(settled) as PathTemplate),
    placeholderData: keepPreviousData,
  });
  const checking = settled !== sending || check.isPlaceholderData || check.isPending;
  const ownProblems = optionProblems(template);
  const problems = ownProblems.length > 0 ? ownProblems : (check.data?.problems ?? []);
  const invalid = problems.length > 0 || check.data?.valid === false;
  const notReady = invalid || checking || check.isError;

  // A refusal for problems the last check did not report, so ask again and show them.
  const recheck = (error: Error) => {
    if (refusedAs(error, 'invalid_template')) void client.invalidateQueries({ queryKey: ['naming-check'] });
  };

  const save = useMutation({
    mutationFn: (sent: { template: PathTemplate; version: number }) =>
      api.saveTemplate(sent.template, sent.version),
    onSuccess: (result, sent) => {
      client.setQueryData(['naming-template'], result);
      // Anything typed while the save was on its way stays as an unsaved edit.
      onDraft((current) =>
        current === null || sameTemplate(current.template, sent.template)
          ? null
          : { ...current, version: result.version },
      );
      setJustSaved(true);
      void client.invalidateQueries({ queryKey: ['naming-preview'] });
    },
    onError: recheck,
  });
  const conflicted = refusedAs(save.error, 'template_changed');
  const discard = () => {
    onDraft(null);
    save.reset();
    create.reset();
  };
  const reload = async () => {
    try {
      await client.refetchQueries({ queryKey: ['naming-template'] }, { throwOnError: true });
    } catch {
      return; // The edits stay until there is a saved template to replace them with.
    }
    discard();
  };

  const latest = useQuery({ queryKey: ['naming-preview'], queryFn: api.latestPreview });
  const create = useMutation({
    mutationFn: async (sent: PathTemplate) => {
      const before = latest.data?.id;
      try {
        return await api.createPreview(sent);
      } catch (error) {
        if (!mayHaveFinished(error)) throw error;
        const found = await api.latestPreview().catch(() => null);
        if (found && found.id !== before && sameTemplate(found.template, sent)) return found;
        throw error;
      }
    },
    onSuccess: (result) => client.setQueryData(['naming-preview'], result),
    onError: recheck,
  });
  const preview = () => create.mutate(cleanTemplate(template));

  const change = (next: PathTemplate) => {
    setJustSaved(false);
    // "Someone else saved" stays true whatever is typed; other refusals were about the old text.
    if (!conflicted) save.reset();
    if (!create.isPending) create.reset();
    onDraft({ version, template: next });
  };

  return (
    <>
      <Card withBorder radius="md" padding="md">
        <Stack gap="md">
          <Title order={4}>Template</Title>
          <Text size="sm">
            {neverSaved
              ? 'Nothing saved yet, so every file keeps its current name. The choices below are a starting point.'
              : `Your saved template, from ${new Date(saved.saved_at ?? '').toLocaleString()}${unsaved ? ', with your changes' : ''}.`}
          </Text>
          <NamingEditor saved={saved} template={template} problems={problems} onChange={change} />

          {check.error && (
            <Alert color="red" title="Could not check this template">
              <Stack gap="xs" align="flex-start">
                <Text size="sm">{check.error.message}</Text>
                <Button size="compact-sm" variant="default" onClick={() => void check.refetch()}>
                  Check again
                </Button>
              </Stack>
            </Alert>
          )}
          {invalid && (
            <Text size="sm" c="red" role="alert">
              Fix the problems above to see samples, save or preview.
            </Text>
          )}

          <Group gap="xs">
            <Button
              loading={save.isPending}
              disabled={notReady || (!neverSaved && !unsaved)}
              onClick={() => save.mutate({ template: cleanTemplate(template), version })}
            >
              Save template
            </Button>
            <Button variant="light" loading={create.isPending} disabled={notReady} onClick={preview}>
              Preview library
            </Button>
            {unsaved && (
              <Button variant="subtle" onClick={discard}>
                Discard changes
              </Button>
            )}
          </Group>
          {unsaved && (
            <Text size="sm" c="yellow">
              Not saved. Your changes are kept while you visit other pages, but are lost if you reload or sign
              out.
            </Text>
          )}
          {justSaved && !unsaved && (
            <Text size="sm" c="teal" role="status">
              Saved. No file or approval has changed.
            </Text>
          )}
          {save.error && (
            <Alert color="red" title="Not saved">
              <Stack gap="xs" align="flex-start">
                <Text size="sm">{save.error.message}</Text>
                {conflicted && (
                  <Button size="compact-sm" variant="default" onClick={() => void reload()}>
                    Discard my changes and load it
                  </Button>
                )}
              </Stack>
            </Alert>
          )}
        </Stack>
      </Card>

      {!invalid && !check.error && (
        <Card withBorder radius="md" padding="md">
          <Stack gap="sm">
            <Group gap="xs">
              <Title order={4}>Sample</Title>
              {checking && (
                <Text size="xs" c="dimmed" role="status">
                  Checking…
                </Text>
              )}
            </Group>
            <Text size="sm" c="dimmed">
              Made-up tracks, not from your library. They update as you type.
            </Text>
            {check.data && (
              <PathTable
                fallbacks={template.fallbacks}
                rows={check.data.examples.map((example, index) => ({
                  key: String(index),
                  current: example.current_path,
                  projected: example.projected_path,
                  status: example.status,
                  notes: example.notes,
                  tags: Object.entries(example.tags)
                    .filter(([, value]) => value)
                    .map(([name, value]) => `${name.replaceAll('_', ' ')} "${value}"`)
                    .join(', '),
                }))}
              />
            )}
          </Stack>
        </Card>
      )}

      <Stack gap="sm">
        <Title order={3}>Library preview</Title>
        {create.isPending && (
          <Text size="sm" role="status">
            Working out the preview. This can take a while for a large library.
          </Text>
        )}
        {create.error && (
          <Alert color="red" title="No new preview">
            <Stack gap="xs" align="flex-start">
              <Text size="sm">
                {mayHaveFinished(create.error)
                  ? 'No answer came back. The preview may still be being worked out, so look for it in a moment before trying again.'
                  : create.error.message}
              </Text>
              {mayHaveFinished(create.error) ? (
                <Button
                  size="compact-sm"
                  variant="default"
                  onClick={() => {
                    create.reset();
                    void latest.refetch();
                  }}
                >
                  Look for the preview
                </Button>
              ) : (
                <Button size="compact-sm" variant="default" disabled={notReady} onClick={preview}>
                  Try again
                </Button>
              )}
            </Stack>
          </Alert>
        )}
        {latest.isPending && <Loader size="sm" aria-label="Loading the preview" />}
        {latest.error && (
          <Alert color="red" title="Could not load the last preview">
            <Stack gap="xs" align="flex-start">
              <Text size="sm">{latest.error.message}</Text>
              <Button size="compact-sm" variant="default" onClick={() => void latest.refetch()}>
                Try again
              </Button>
            </Stack>
          </Alert>
        )}
        {latest.data === null && !create.isPending && (
          <Text size="sm">
            No preview yet. Choose Preview library to see each track&apos;s path now and how it would be.
          </Text>
        )}
        {latest.data && (
          <NamingPreview
            initial={initial}
            preview={latest.data}
            savedVersion={saved.version}
            earlierPattern={!sameTemplate(latest.data.template, template)}
            onPreviewAgain={preview}
            cannotPreview={notReady}
            previewing={create.isPending}
            onOpenProposals={onOpenProposals}
            onOpenDuplicates={onOpenDuplicates}
            onOpenMetadata={onOpenMetadata}
          />
        )}
      </Stack>
    </>
  );
}
