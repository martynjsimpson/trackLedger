import { Button, Group, Stack, Text } from '@mantine/core';
import type { ArtistRef, MetadataProblem } from '../api';
import { fieldLabel } from './proposalText';

/** One problem with one value, in the server's words. */
export function ProblemText({
  problem,
  onOpenArtist,
}: {
  problem: MetadataProblem;
  onOpenArtist?: (artist: ArtistRef) => void;
}) {
  const spelledArtist =
    problem.kind === 'spelled' && (problem.field === 'artist' || problem.field === 'album_artist');
  return (
    <Stack gap={0} style={{ overflowWrap: 'anywhere' }}>
      {/* An unclear credit is about the artist and title together, shown above. */}
      {problem.kind !== 'credit' && (
        <Text size="sm">
          {fieldLabel(problem.field)}: <b>{problem.value ?? 'empty'}</b>
        </Text>
      )}
      <Text size="xs" c="dimmed">
        {problem.reason_text}
      </Text>
      {spelledArtist && <Artists artists={problem.artists} onOpen={onOpenArtist} />}
    </Stack>
  );
}

function Artists({
  artists,
  onOpen,
}: {
  artists: MetadataProblem['artists'];
  onOpen?: (artist: ArtistRef) => void;
}) {
  if (artists.length === 0) {
    return (
      <Text size="xs" c="dimmed">
        Accept a match for one of these tracks to settle it.
      </Text>
    );
  }
  return (
    <Group gap="xs" mt={4}>
      {artists.length > 1 && <Text size="xs">These are {artists.length} different artists.</Text>}
      {onOpen &&
        artists.map((artist) => (
          <Button
            key={artist.artist_id}
            variant="light"
            size="compact-xs"
            onClick={(event) => {
              // The row around it opens the track.
              event.stopPropagation();
              onOpen(artist);
            }}
          >
            {artists.length > 1 ? artist.name : `Choose a name for ${artist.name}`}
          </Button>
        ))}
    </Group>
  );
}
