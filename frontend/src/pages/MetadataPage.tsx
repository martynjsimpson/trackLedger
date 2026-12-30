import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Group, Loader, Progress, Stack, Text, Tabs, Title } from '@mantine/core';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import {
  api, type ArtistRef, type MetadataState, type MetadataSummary, type RuleRef,
} from '../api';
import { Albums } from '../components/Albums';
import { Artists } from '../components/Artists';
import { Audio } from '../components/Audio';
import { Covers } from '../components/Covers';
import { type MatchFilters, Matches, STARTING_FILTERS } from '../components/Matches';
import { MetadataTrackDrawer } from '../components/MetadataTrackDrawer';
import { CoverRefused, SoundRefused } from '../components/OnlineServices';
import { Problems } from '../components/Problems';
import { REVIEW_KEYS, STATE_LABEL, useMetadataSummary } from '../components/metadataText';
import { Rules } from '../components/Rules';
import type { CatalogueTarget } from './CataloguePage';
import type { SettingsSection } from './SettingsPage';

/** What MusicBrainz said about the tracks, and the owner's answers. Nothing here changes a file. */

const STATES = Object.keys(STATE_LABEL) as MetadataState[];

export function MetadataPage({
  initialFile = null,
  onOpenProposals,
  onOpenCatalogue,
  onOpenNaming,
  onOpenSettings,
}: {
  initialFile?: string | null;
  onOpenProposals?: (proposalId?: string) => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
  onOpenNaming?: () => void;
  onOpenSettings?: (section: SettingsSection) => void;
}) {
  const client = useQueryClient();
  const summary = useMetadataSummary();
  const [open, setOpen] = useState<string | null>(initialFile);
  // Held here because the track drawer and the problems both link to an artist.
  const [picked, setPicked] = useState<string | null>(null);
  const [artist, setArtist] = useState<ArtistRef | null>(null);
  const openArtist = (chosen: ArtistRef) => {
    setOpen(null);
    setArtist(chosen);
    setPicked('artists');
  };
  // The lists and the open track follow the counts and a lookup's progress.
  const data = summary.data;
  const changed = data && JSON.stringify([data.counts, data.lookup?.job_id, data.lookup?.done]);
  const seen = useRef(changed);
  useEffect(() => {
    // Not on the first answer: the lists are only then being asked for.
    if (seen.current !== undefined && seen.current !== changed) {
      for (const key of REVIEW_KEYS) void client.invalidateQueries({ queryKey: [key] });
      void client.invalidateQueries({ queryKey: ['metadata-file'] });
      void client.invalidateQueries({ queryKey: ['album-summary'] });
      void client.invalidateQueries({ queryKey: ['albums'] });
      void client.invalidateQueries({ queryKey: ['cover-summary'] });
      void client.invalidateQueries({ queryKey: ['covers'] });
      void client.invalidateQueries({ queryKey: ['metadata-problems'] });
      void client.invalidateQueries({ queryKey: ['metadata-problem-summary'] });
      void client.invalidateQueries({ queryKey: ['artist-summary'] });
      void client.invalidateQueries({ queryKey: ['artists'] });
      void client.invalidateQueries({ queryKey: ['artist'] });
      void client.invalidateQueries({ queryKey: ['artist-tracks'] });
    }
    seen.current = changed;
  }, [changed, client]);

  const enabled = data?.provider.enabled ?? false;
  const hasResults = !!data && STATES.some((key) => key !== 'not_looked_up' && data.counts[key] > 0);

  return (
    <Stack gap="md">
      <Title order={2}>Metadata</Title>
      {summary.error && (
        <Alert color="red" title="Could not load the metadata page">
          {summary.error.message}
        </Alert>
      )}
      {summary.isPending && <Loader />}

      {data && <Services summary={data} onOpenSettings={onOpenSettings} />}

      {data?.lookup && <Running lookup={data.lookup} />}

      {data && (
        <Sections
          summary={data}
          looked={enabled || hasResults}
          picked={picked}
          onPick={setPicked}
          artist={artist}
          onArtist={setArtist}
          onOpenArtist={openArtist}
          onOpen={setOpen}
          onOpenProposals={onOpenProposals}
          onOpenCatalogue={onOpenCatalogue}
          onOpenNaming={onOpenNaming}
          onOpenTidying={onOpenSettings && (() => onOpenSettings('credit-tidying'))}
        />
      )}

      <MetadataTrackDrawer
        fileId={open}
        onClose={() => setOpen(null)}
        onOpenProposals={onOpenProposals}
        onOpenArtist={openArtist}
      />
    </Stack>
  );
}

/** What is refused, and what is off or not set up. The switches are on Settings. */
function Services({
  summary,
  onOpenSettings,
}: {
  summary: MetadataSummary;
  onOpenSettings?: (section: SettingsSection) => void;
}) {
  const { provider, sound, covers } = summary;
  const off = [
    { name: 'MusicBrainz', state: provider.enabled ? null : 'off' },
    { name: 'AcoustID', state: !sound.configured ? 'not set up' : sound.enabled ? null : 'off' },
    { name: 'Cover Art Archive', state: covers.enabled ? null : 'off' },
  ];
  return (
    <>
      <SoundRefused sound={sound} />
      <CoverRefused covers={covers} />
      {off.map(
        ({ name, state }) =>
          state && (
            <Group key={name} gap="xs" role="group" aria-label={name}>
              <Text size="sm">
                {name} is {state}.
              </Text>
              {onOpenSettings && (
                <Button
                  size="compact-sm"
                  variant="light"
                  aria-label={`Open Settings for ${name}`}
                  onClick={() => onOpenSettings('online-services')}
                >
                  Open Settings
                </Button>
              )}
            </Group>
          ),
      )}
    </>
  );
}

function Sections({
  summary,
  looked,
  picked,
  onPick,
  artist,
  onArtist,
  onOpenArtist,
  onOpen,
  onOpenProposals,
  onOpenCatalogue,
  onOpenNaming,
  onOpenTidying,
}: {
  summary: MetadataSummary;
  /** There are lookups to show, or one can be started. */
  looked: boolean;
  /** Null until a tab is picked, so that turning the provider on brings the tracks forward. */
  picked: string | null;
  onPick: (tab: string | null) => void;
  artist: ArtistRef | null;
  onArtist: (artist: ArtistRef | null) => void;
  onOpenArtist: (artist: ArtistRef) => void;
  onOpen: (fileId: string) => void;
  onOpenProposals?: (proposalId?: string) => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
  onOpenNaming?: () => void;
  onOpenTidying?: () => void;
}) {
  // Held here because the rules link to the tracks one of them accepted.
  const [filters, setFilters] = useState<MatchFilters>(STARTING_FILTERS);
  const [albumRule, setAlbumRule] = useState<RuleRef | null>(null);

  return (
    <>
      <Alert color="blue">
        Your answers become proposals at the next simulation. Nothing here changes a file.
      </Alert>
      <Tabs
        value={picked ?? (looked ? 'matches' : 'problems')}
        onChange={onPick}
        keepMounted={false}
      >
        <Tabs.List mb="md">
          {looked && <Tabs.Tab value="matches">Matches</Tabs.Tab>}
          {looked && <Tabs.Tab value="albums">Albums</Tabs.Tab>}
          {looked && <Tabs.Tab value="covers">Covers</Tabs.Tab>}
          {looked && <Tabs.Tab value="artists">Artists</Tabs.Tab>}
          <Tabs.Tab value="audio">Audio</Tabs.Tab>
          <Tabs.Tab value="problems">Problems</Tabs.Tab>
          {looked && <Tabs.Tab value="rules">Rules</Tabs.Tab>}
        </Tabs.List>
        <Tabs.Panel value="matches">
          <Matches
            summary={summary}
            filters={filters}
            onFilters={setFilters}
            onOpen={onOpen}
            onOpenProposals={onOpenProposals && (() => onOpenProposals())}
          />
        </Tabs.Panel>
        <Tabs.Panel value="albums">
          <Albums
            summary={summary}
            rule={albumRule}
            onClearRule={() => setAlbumRule(null)}
            onOpen={onOpen}
            onOpenProposals={onOpenProposals}
          />
        </Tabs.Panel>
        <Tabs.Panel value="covers">
          <Covers summary={summary} onOpen={onOpen} onOpenProposals={onOpenProposals} />
        </Tabs.Panel>
        <Tabs.Panel value="artists">
          <Artists
            summary={summary}
            artist={artist}
            onArtist={onArtist}
            onOpen={onOpen}
            onOpenProposals={onOpenProposals && (() => onOpenProposals())}
          />
        </Tabs.Panel>
        <Tabs.Panel value="audio">
          <Audio onOpen={onOpen} onOpenCatalogue={onOpenCatalogue} />
        </Tabs.Panel>
        <Tabs.Panel value="problems">
          <Problems
            onOpen={onOpen}
            onOpenArtist={onOpenArtist}
            onOpenProposals={onOpenProposals && (() => onOpenProposals())}
            onOpenCatalogue={onOpenCatalogue}
            onOpenTidying={onOpenTidying}
          />
        </Tabs.Panel>
        <Tabs.Panel value="rules">
          <Rules
            onShowTracks={(rule) => {
              if (rule.kind === 'accept_album') {
                setAlbumRule(rule);
                onPick('albums');
              } else {
                setFilters({ accepted_by: rule.rule_key });
                onPick('matches');
              }
            }}
            onOpenArtists={() => onPick('artists')}
            onOpenTidying={onOpenTidying}
            onOpenNaming={onOpenNaming}
          />
        </Tabs.Panel>
      </Tabs>
    </>
  );
}

function Running({ lookup }: { lookup: NonNullable<MetadataSummary['lookup']> }) {
  const client = useQueryClient();
  const stop = useMutation({
    mutationFn: () => api.cancelJob(lookup.job_id),
    onSuccess: () => client.invalidateQueries({ queryKey: ['metadata-summary'] }),
  });
  const { done, total } = lookup;
  const stopping = lookup.state === 'cancel_requested';
  return (
    <Card withBorder radius="md" padding="md">
      <Stack gap="xs">
        <Group justify="space-between" gap="xs">
          <Text size="sm">
            {total
              ? `${(done ?? 0).toLocaleString()} of ${total.toLocaleString()} tracks`
              : 'Waiting to start'}
          </Text>
          <Button
            variant="light"
            size="xs"
            loading={stop.isPending}
            disabled={stopping}
            onClick={() => stop.mutate()}
          >
            {stopping ? 'Stopping' : 'Stop'}
          </Button>
        </Group>
        <Progress
          aria-label="Lookup progress"
          value={total ? Math.min(100, (100 * (done ?? 0)) / total) : 100}
          animated={!total}
        />
        {stop.error && <Alert color="red">{stop.error.message}</Alert>}
      </Stack>
    </Card>
  );
}
