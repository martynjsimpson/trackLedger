import { useEffect, useState } from 'react';
import {
  Alert, Badge, Button, Card, Group, Loader, Pagination, SimpleGrid, Stack, Table, Text,
  TextInput,
  Title, UnstyledButton,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api, type ArtistRef, type ArtistState, type MetadataSummary } from '../api';
import { ArtistView } from './ArtistView';
import { MetricCard } from './MetricCard';

/** The artists found on accepted matches, and one name for each. */

const STATES: Record<ArtistState, string> = {
  several_spellings: 'Written more than one way',
  new_spelling: 'New spelling',
  chosen: 'Name chosen',
  all: 'All artists',
};

export function Artists({
  summary,
  artist,
  onArtist,
  onOpen,
  onOpenProposals,
  initialState = '',
}: {
  /** The list another page asked for. */
  initialState?: string;
  summary: MetadataSummary;
  artist: ArtistRef | null;
  onArtist: (artist: ArtistRef | null) => void;
  onOpen: (fileId: string) => void;
  onOpenProposals?: () => void;
}) {
  // Held here so that coming back from an artist returns to the same list.
  const [state, setState] = useState<ArtistState>(
    () => (Object.keys(STATES) as ArtistState[]).find((key) => key === initialState)
      ?? 'several_spellings',
  );
  const [search, setSearch] = useState('');
  const [page, setPage] = useState(1);
  const counts = useQuery({ queryKey: ['artist-summary'], queryFn: api.artistSummary });
  const data = counts.data;

  if (artist) {
    return (
      <ArtistView
        key={artist.artist_id}
        artist={artist}
        onBack={() => onArtist(null)}
        onOpen={onOpen}
        onOpenProposals={onOpenProposals}
      />
    );
  }
  if (counts.error) {
    return (
      <Alert color="red" title="Could not load the artists">
        {counts.error.message}
      </Alert>
    );
  }
  if (!data) return <Loader />;
  if (data.counts.all === 0) {
    if (summary.counts.accepted === 0) {
      return (
        <Text size="sm">Artists are recognised from matches you accepted. Accept some first.</Text>
      );
    }
    return (
      <Group gap="xs">
        <Text size="sm">Run a simulation to list your artists.</Text>
        {onOpenProposals && (
          <Button size="compact-sm" variant="light" onClick={onOpenProposals}>
            Go to Proposals
          </Button>
        )}
      </Group>
    );
  }

  return (
    <Stack gap="md">
      {data.simulated_at && data.behind && (
        <Alert color="yellow">
          As of the simulation on {new Date(data.simulated_at).toLocaleString()}. Something has
          changed since.
        </Alert>
      )}
      <SimpleGrid cols={{ base: 2, sm: 4 }} spacing="md">
        {(Object.keys(STATES) as ArtistState[]).map((key) => (
          <MetricCard
            key={key}
            opens="View these artists"
            metric={{
              key,
              label: STATES[key],
              state: 'ok',
              count: data.counts[key],
              detail: null,
              filter: key,
            }}
            onOpen={() => {
              setState(key);
              setPage(1);
            }}
          />
        ))}
      </SimpleGrid>
      <Title order={3}>{STATES[state]}</Title>
      <TextInput
        label="Search"
        value={search}
        onChange={(event) => {
          setSearch(event.currentTarget.value);
          setPage(1);
        }}
        maw={320}
      />
      <List state={state} search={search} page={page} onPage={setPage} onArtist={onArtist} />
    </Stack>
  );
}

function List({
  state,
  search,
  page,
  onPage,
  onArtist,
}: {
  state: ArtistState;
  search: string;
  page: number;
  onPage: (page: number) => void;
  onArtist: (artist: ArtistRef) => void;
}) {
  const filter = { state, search, page };
  const { data, error, isPending } = useQuery({
    queryKey: ['artists', filter],
    queryFn: () => api.artists(filter),
    placeholderData: (previous) => previous,
  });
  const last = data ? Math.max(1, data.pages) : page;
  // The page is the parent's, so it cannot be set while rendering.
  useEffect(() => {
    if (page > last) onPage(last);
  }, [page, last, onPage]);

  if (error) {
    return (
      <Alert color="red" title="Could not load the artists">
        {error.message}
      </Alert>
    );
  }
  if (isPending) return <Loader />;

  return (
    <>
      <Text size="sm" c="dimmed">
        {data.total.toLocaleString()} {data.total === 1 ? 'artist' : 'artists'}
      </Text>
      <Card withBorder radius="md" padding={0}>
        <Table highlightOnHover style={{ overflowWrap: 'anywhere' }}>
          <Table.Tbody>
            {data.artists.map((row) => (
              <Table.Tr
                key={row.artist_id}
                style={{ cursor: 'pointer' }}
                onClick={() => onArtist({ provider: row.provider, artist_id: row.artist_id })}
              >
                <Table.Td>
                  <Stack gap={4} align="flex-start">
                    {/* A button so the artist can be opened from the keyboard. */}
                    <UnstyledButton fz="sm" fw={600}>
                      {row.name}
                    </UnstyledButton>
                    {row.disambiguation && (
                      <Text size="xs" c="dimmed">
                        {row.disambiguation}
                      </Text>
                    )}
                    <Text size="xs" c="dimmed">
                      {row.tracks.toLocaleString()} {row.tracks === 1 ? 'track' : 'tracks'},{' '}
                      {row.spellings.toLocaleString()}{' '}
                      {row.spellings === 1 ? 'spelling' : 'spellings'}
                      {state === 'several_spellings' &&
                        row.spellings === 1 &&
                        ', not the one on MusicBrainz'}
                    </Text>
                    {(row.new_spellings > 0 || row.shares_name) && (
                      <Group gap="xs">
                        {row.new_spellings > 0 && (
                          <Badge size="sm" variant="light" color="yellow">
                            New spelling
                          </Badge>
                        )}
                        {row.shares_name && (
                          <Badge size="sm" variant="light" color="gray">
                            Shares a name
                          </Badge>
                        )}
                      </Group>
                    )}
                  </Stack>
                </Table.Td>
              </Table.Tr>
            ))}
          </Table.Tbody>
        </Table>
        {data.artists.length === 0 && (
          <Text p="lg" c="dimmed" ta="center" size="sm">
            No artists here.
          </Text>
        )}
      </Card>
      {data.pages > 1 && (
        <Group justify="center">
          <Pagination
            value={page}
            onChange={onPage}
            total={data.pages}
            siblings={1}
            getControlProps={(control) => ({ 'aria-label': control })}
          />
        </Group>
      )}
    </>
  );
}
