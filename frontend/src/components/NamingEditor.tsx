import { Alert, Code, NativeSelect, NumberInput, SimpleGrid, Stack, Text, TextInput } from '@mantine/core';
import type { NamingPreset, PathTemplate, SavedNaming, TemplateProblem } from '../api';
import { WRAP } from './NamingPaths';

const REPLACEMENTS = [
  { value: '_', label: 'Underscore _' },
  { value: '-', label: 'Hyphen -' },
  { value: ' ', label: 'Space' },
  { value: '', label: 'Nothing' },
];

const FALLBACKS = [
  { key: 'artist', label: 'When there is no artist' },
  { key: 'album', label: 'When there is no album' },
  { key: 'year', label: 'When there is no year' },
  { key: 'genre', label: 'When there is no genre' },
] as const;

/** Limits the server sets on options that are typed rather than chosen. */
export function optionProblems(template: PathTemplate): TemplateProblem[] {
  const problems: TemplateProblem[] = [];
  const bytes = template.max_name_bytes;
  if (!Number.isInteger(bytes) || bytes < 64 || bytes > 255) {
    problems.push({ where: 'max_name_bytes', code: 'range', message: 'Enter a number from 64 to 255.', position: null });
  }
  if (template.articles.filter((word) => word.trim()).length > 10) {
    problems.push({ where: 'articles', code: 'range', message: 'Use at most 10 words.', position: null });
  }
  return problems;
}

/** Where a problem can be shown beside its field; anything else is listed at the top. */
const PLACED = [
  'folder', 'filename', 'fallbacks', 'fallbacks.artist', 'fallbacks.album', 'fallbacks.year',
  'fallbacks.genre', 'max_name_bytes', 'articles',
];

function words(problem: TemplateProblem): string {
  // For these two the position is always the start, which points at nothing.
  const pointed = problem.position !== null && !['empty_name', 'too_deep'].includes(problem.code);
  return pointed ? `${problem.message} (character ${(problem.position ?? 0) + 1})` : problem.message;
}

export function NamingEditor({
  saved,
  template,
  problems,
  onChange,
}: {
  saved: SavedNaming;
  template: PathTemplate;
  problems: TemplateProblem[];
  onChange: (next: PathTemplate) => void;
}) {
  const set = (next: Partial<PathTemplate>) => onChange({ ...template, ...next });
  const errorFor = (where: string) => {
    const mine = problems.filter((problem) => problem.where === where);
    return mine.length > 0 ? mine.map(words).join(' ') : undefined;
  };
  const unplaced = problems.filter((problem) => !PLACED.includes(problem.where));

  const shape = (kind: 'folder' | 'filename', label: string, presets: NamingPreset[]) => {
    const chosen = template[kind];
    const custom = chosen.preset === 'custom';
    return (
      <Stack gap={4}>
        <NativeSelect
          label={label}
          value={chosen.preset}
          data={[
            ...presets.filter((p) => p.key !== 'custom').map((p) => ({ value: p.key, label: p.label })),
            { value: 'custom', label: 'Custom' },
          ]}
          onChange={(event) => {
            const preset = event.currentTarget.value;
            // Custom starts from the pattern already showing, so it can be adjusted.
            const pattern =
              preset === 'custom' ? chosen.pattern : (presets.find((p) => p.key === preset)?.pattern ?? '');
            set({ [kind]: { preset, pattern } });
          }}
        />
        {custom ? (
          <TextInput
            label={`${label} pattern`}
            value={chosen.pattern}
            maxLength={500}
            error={errorFor(kind)}
            spellCheck={false}
            autoComplete="off"
            onChange={(event) => set({ [kind]: { preset: 'custom', pattern: event.currentTarget.value } })}
          />
        ) : (
          <>
            <Text size="xs" c="dimmed" style={WRAP}>
              {chosen.pattern ? <Code style={{ whiteSpace: 'pre-wrap' }}>{chosen.pattern}</Code> : 'No folders.'}
            </Text>
            {errorFor(kind) && (
              <Text size="xs" c="red">
                {errorFor(kind)}
              </Text>
            )}
          </>
        )}
      </Stack>
    );
  };

  return (
    <Stack gap="md">
      {unplaced.length > 0 && (
        <Alert color="red" title="Problems with this template">
          {unplaced.map((problem, index) => (
            <Text key={index} size="sm">
              {words(problem)}
            </Text>
          ))}
        </Alert>
      )}
      <SimpleGrid cols={{ base: 1, sm: 2 }}>
        {shape('folder', 'Folder shape', saved.folder_presets)}
        {shape('filename', 'Filename', saved.filename_presets)}
      </SimpleGrid>

      <details>
        <summary style={{ cursor: 'pointer' }}>
          <Text span size="sm" fw={600}>
            How to write a pattern, and how names are built
          </Text>
        </summary>
        <Stack gap={6} mt="xs">
          <Text size="sm">
            <Code>{'{field}'}</Code> puts in a value. <Code>[ … ]</Code> disappears if a field inside it is
            empty, and cannot go inside another. <Code>/</Code> starts a new folder, in the folder pattern
            only, up to 8 folders. Type a bracket or brace twice to show it as itself.
          </Text>
          {saved.fields.map((field) => (
            <Text key={field.name} size="sm" style={WRAP}>
              <Code>{`{${field.name}}`}</Code> {field.label}
              {field.needs_brackets ? '. Only inside [ ].' : ''}
            </Text>
          ))}
          <Text size="sm">
            A filename needs <Code>{'{song}'}</Code> or <Code>{'{title}'}</Code>. <Code>{'{main_artist}'}</Code>{' '}
            also needs <Code>{'{guests}'}</Code>, and <Code>{'{song}'}</Code> needs <Code>{'{guests}'}</Code> and{' '}
            <Code>{'{version}'}</Code>, so that no part of a tag is lost.
          </Text>
          <Text size="sm">
            Guests marked &quot;feat.&quot; are read once and not repeated. A version is the last bracketed
            text at the end of a title. A compilation is grouped by its album artist tag; without one, its
            tracks are grouped by each artist.
          </Text>
          <Text size="sm">
            A file with no title is left alone. Characters that some computers refuse are replaced. Dots at
            the start of a name are removed. A name that is too long is shortened. The file ending, such as
            .mp3, is kept as it is.
          </Text>
          {saved.reserved_places.length > 0 && (
            <Text size="sm" style={WRAP}>
              Kept for TrackLedger, so not to be used: {saved.reserved_places.join(', ')}.
            </Text>
          )}
        </Stack>
      </details>

      <SimpleGrid cols={{ base: 1, sm: 2, lg: 3 }}>
        <NativeSelect
          label="Digits in a track number"
          value={String(template.track_digits)}
          data={['1', '2', '3', '4']}
          onChange={(event) => set({ track_digits: Number(event.currentTarget.value) })}
        />
        <NativeSelect
          label="Replace refused characters with"
          value={template.replacement}
          data={REPLACEMENTS}
          onChange={(event) => set({ replacement: event.currentTarget.value })}
        />
        <NumberInput
          label="Longest name, in bytes"
          description="64 to 255. Accented letters take more than one."
          value={template.max_name_bytes || ''}
          allowDecimal={false}
          allowNegative={false}
          error={errorFor('max_name_bytes')}
          onChange={(value) => set({ max_name_bytes: Number(value) })}
        />
        <TextInput
          label="Words to skip at the start of an artist"
          description="Separate with commas."
          value={template.articles.join(',')}
          error={errorFor('articles')}
          onChange={(event) => set({ articles: event.currentTarget.value.split(',') })}
        />
        <NativeSelect
          label="Those words in folder names"
          value={template.article_style}
          data={[
            { value: 'keep', label: 'Leave at the start' },
            { value: 'move_to_end', label: 'Put at the end (Beatles, The)' },
          ]}
          onChange={(event) =>
            set({ article_style: event.currentTarget.value === 'move_to_end' ? 'move_to_end' : 'keep' })
          }
        />
      </SimpleGrid>

      <Stack gap={4}>
        {errorFor('fallbacks') && (
          <Text size="sm" c="red">
            {errorFor('fallbacks')}
          </Text>
        )}
        <SimpleGrid cols={{ base: 1, sm: 2 }}>
          {FALLBACKS.map(({ key, label }) => (
            <TextInput
              key={key}
              label={label}
              value={template.fallbacks[key]}
              error={errorFor(`fallbacks.${key}`)}
              onChange={(event) => set({ fallbacks: { ...template.fallbacks, [key]: event.currentTarget.value } })}
            />
          ))}
        </SimpleGrid>
      </Stack>
    </Stack>
  );
}
