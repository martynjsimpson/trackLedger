import { useState, type ReactNode } from 'react';
import { Alert, Button, Card, Group, Loader, Stack, Text, TextInput, Title } from '@mantine/core';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import {
  api, type MetadataCandidate, type MetadataDetail, type SearchByHand,
} from '../api';

/** Asking MusicBrainz about one track in the owner's own words, or by an ID or link. */
export function ManualSearch({
  data,
  offered,
  bySound,
  result,
}: {
  data: MetadataDetail;
  /** False while MusicBrainz is off: what was found stays on show. */
  offered: boolean;
  /** AcoustID is set up and on. */
  bySound: boolean;
  result: (candidate: MetadataCandidate, acceptable: boolean) => ReactNode;
}) {
  const client = useQueryClient();
  const fileId = data.file.file_id;
  const [mode, setMode] = useState<'words' | 'link' | null>(null);
  const [artist, setArtist] = useState(data.current.artist ?? '');
  const [title, setTitle] = useState(data.current.title ?? '');
  const [link, setLink] = useState('');
  const ask = useMutation({
    mutationFn: (search: SearchByHand) => api.searchByHand(fileId, search),
    onSuccess: (detail) => {
      setMode(null);
      client.setQueryData(['metadata-file', fileId], detail);
    },
  });
  const { search } = data;
  const waiting = search?.status === 'waiting';
  if (!offered && !search) return null;

  const again = (): SearchByHand | null => {
    if (!search) return null;
    if (search.kind === 'sound') return { sound: true };
    if (search.kind === 'recording') return { recording: search.recording_id ?? '' };
    return { artist: search.artist ?? '', title: search.title ?? '' };
  };
  // The cursor goes to the first field still to be filled in.
  const titleFirst = !!data.current.artist && !data.current.title;
  const open = (next: 'words' | 'link') => {
    ask.reset();
    setMode(next);
  };

  return (
    <Card withBorder radius="md" padding="sm" role="group" aria-label="Search by hand">
      <Stack gap="xs" align="flex-start">
        <Title order={5}>Search by hand</Title>
        {offered && !waiting && (
          <Group gap="xs">
            <Button size="xs" variant="light" onClick={() => open('words')}>
              Search MusicBrainz
            </Button>
            <Button size="xs" variant="default" onClick={() => open('link')}>
              Use a link or ID
            </Button>
            {bySound && (
              <Button
                size="xs"
                variant="default"
                loading={ask.isPending && 'sound' in ask.variables}
                onClick={() => {
                  setMode(null);
                  ask.mutate({ sound: true });
                }}
              >
                Identify by sound
              </Button>
            )}
          </Group>
        )}
        {mode && !waiting && (
          <form
            style={{ width: '100%' }}
            onSubmit={(event) => {
              event.preventDefault();
              ask.mutate(mode === 'link' ? { recording: link } : { artist, title });
            }}
          >
            <Stack gap="xs" align="flex-start">
              {mode === 'words' ? (
                <>
                  <TextInput
                    w="100%"
                    label="Artist"
                    autoFocus={!titleFirst}
                    value={artist}
                    onChange={(event) => setArtist(event.currentTarget.value)}
                  />
                  <TextInput
                    w="100%"
                    label="Title"
                    autoFocus={titleFirst}
                    value={title}
                    onChange={(event) => setTitle(event.currentTarget.value)}
                  />
                </>
              ) : (
                <TextInput
                  w="100%"
                  label="MusicBrainz recording link or ID"
                  autoFocus
                  value={link}
                  onChange={(event) => setLink(event.currentTarget.value)}
                />
              )}
              <Button
                type="submit"
                size="xs"
                loading={ask.isPending}
                disabled={mode === 'link' ? !link.trim() : !artist.trim() || !title.trim()}
              >
                Search
              </Button>
            </Stack>
          </form>
        )}
        {ask.error && <Alert color="red">{ask.error.message}</Alert>}
        {search && (
          <Text size="sm">
            {search.kind === 'words'
              ? `You searched for ${search.artist ?? ''} - ${search.title ?? ''}.`
              : search.kind === 'sound'
                ? 'You asked to identify this track by its sound.'
                : 'You asked for a recording by its ID.'}
          </Text>
        )}
        {waiting && (
          <Group gap="xs" wrap="nowrap" role="status">
            <Loader size="xs" />
            <Text size="sm">
              Waiting for {search.kind === 'sound' ? 'AcoustID and MusicBrainz' : 'MusicBrainz'}.{' '}
              {search.kind === 'sound' ? 'They are' : 'It is'} often busy; this can take some
              minutes. You can leave this page.
            </Text>
          </Group>
        )}
        {search && (search.status === 'failed' || search.status === 'stopped') && (
          <>
            <Text size="sm">{search.reason_text ?? 'The search did not finish.'}</Text>
            {offered && (bySound || search.kind !== 'sound') && (
              <Button
                size="xs"
                variant="light"
                loading={ask.isPending}
                onClick={() => {
                  const repeat = again();
                  if (repeat) ask.mutate(repeat);
                }}
              >
                Try again
              </Button>
            )}
          </>
        )}
        {search?.status === 'done' && (
          <>
            {search.joined && (
              <Text size="sm">MusicBrainz now uses another ID for this recording.</Text>
            )}
            {/* A reason beside results says why they can no longer be accepted. */}
            {(search.reason_text || search.candidates.length === 0) && (
              <Text size="sm">{search.reason_text ?? 'Nothing was found.'}</Text>
            )}
            {search.candidates.length > 0 && (
              <Stack gap="xs" w="100%" role="group" aria-label="Search results">
                {search.candidates.map((candidate) => result(candidate, !search.reason_text))}
              </Stack>
            )}
          </>
        )}
      </Stack>
    </Card>
  );
}
