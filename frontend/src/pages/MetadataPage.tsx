import { useEffect, useRef, useState } from 'react';
import { Alert, Button, Card, Group, Loader, Progress, Stack, Text, Tabs, Title } from '@mantine/core';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import {
  api, type ArtistRef, type CoverProvider, type MetadataState, type MetadataSummary, type RuleRef,
  type SoundProvider,
} from '../api';
import { Albums } from '../components/Albums';
import { Artists } from '../components/Artists';
import { Audio } from '../components/Audio';
import { Covers } from '../components/Covers';
import { type MatchFilters, Matches, STARTING_FILTERS } from '../components/Matches';
import { MetadataTrackDrawer } from '../components/MetadataTrackDrawer';
import { Problems } from '../components/Problems';
import { REVIEW_KEYS, STATE_LABEL, useMetadataSummary } from '../components/metadataText';
import { Rules } from '../components/Rules';
import type { CatalogueTarget } from './CataloguePage';

/** What MusicBrainz said about the tracks, and the owner's answers. Nothing here changes a file. */

const STATES = Object.keys(STATE_LABEL) as MetadataState[];

export function MetadataPage({
  initialFile = null,
  onOpenProposals,
  onOpenCatalogue,
  onOpenNaming,
}: {
  initialFile?: string | null;
  onOpenProposals?: (proposalId?: string) => void;
  onOpenCatalogue?: (target: CatalogueTarget) => void;
  onOpenNaming?: () => void;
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
  const enable = useMutation({
    mutationFn: ({ key, enabled }: { key: string; enabled: boolean }) =>
      api.setMetadataProvider(key, enabled),
    onSuccess: () => client.invalidateQueries({ queryKey: ['metadata-summary'] }),
  });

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
  const setEnabled = (value: boolean) => {
    if (data) enable.mutate({ key: data.provider.key, enabled: value });
  };

  return (
    <Stack gap="md">
      <Title order={2}>Metadata</Title>
      {summary.error && (
        <Alert color="red" title="Could not load the metadata page">
          {summary.error.message}
        </Alert>
      )}
      {enable.error && <Alert color="red">{enable.error.message}</Alert>}
      {summary.isPending && <Loader />}

      {data && !enabled && (
        <Card withBorder radius="md" padding="md">
          <Stack gap="xs" align="flex-start">
            <Title order={4}>Look tracks up on MusicBrainz</Title>
            <Text size="sm">
              MusicBrainz is a free, open music encyclopaedia. If you turn this on, TrackLedger asks
              it about the tracks you choose.
            </Text>
            <Text size="sm">
              <b>Sent to musicbrainz.org:</b> artist, title and approximate duration, or the
              MusicBrainz ID or ISRC already in the file; and TrackLedger&apos;s name, version and
              project address. MusicBrainz also sees your internet address.
            </Text>
            <Text size="sm">
              <b>Never sent:</b> your audio, file names, folders, or anything about you.
            </Text>
            <Text size="sm">
              Nothing is sent until you start a lookup. You can turn this off at any time.
            </Text>
            <Button
              loading={enable.isPending && enable.variables.key === data.provider.key}
              onClick={() => setEnabled(true)}
            >
              Turn on MusicBrainz
            </Button>
          </Stack>
        </Card>
      )}

      {data && (
        <SoundCard
          sound={data.sound}
          musicBrainzOn={enabled}
          busy={enable.isPending && enable.variables.key === data.sound.key}
          onSet={(value) => enable.mutate({ key: data.sound.key, enabled: value })}
        />
      )}

      {data && (
        <CoverCard
          covers={data.covers}
          busy={enable.isPending && enable.variables.key === data.covers.key}
          onSet={(value) => enable.mutate({ key: data.covers.key, enabled: value })}
        />
      )}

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
        />
      )}

      {enabled && (
        <Group gap="xs">
          <Button
            variant="default"
            loading={enable.isPending && enable.variables.key === data?.provider.key}
            onClick={() => setEnabled(false)}
          >
            Turn off MusicBrainz
          </Button>
          <Text size="sm" c="dimmed">
            What was found is kept.
          </Text>
        </Group>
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

const REFUSED = {
  application_key: 'application key',
  user_key: 'user key',
  access: 'request',
};

function SoundCard({
  sound,
  musicBrainzOn,
  busy,
  onSet,
}: {
  sound: SoundProvider;
  musicBrainzOn: boolean;
  busy: boolean;
  onSet: (enabled: boolean) => void;
}) {
  return (
    <Card
      withBorder
      radius="md"
      padding="md"
      role="group"
      aria-label="Identify tracks by how they sound"
    >
      <Stack gap="xs" align="flex-start">
        <Title order={4}>Identify tracks by how they sound</Title>
        {!sound.configured ? (
          <Text size="sm">
            Identifying by sound is not set up. It needs two free keys from AcoustID, added to your
            deployment settings: {sound.missing.join(' and ')}. Everything else works without it.
          </Text>
        ) : (
          <>
            {sound.refused && (
              <Alert color="red">
                AcoustID refused the {REFUSED[sound.refused.because]} on{' '}
                {new Date(sound.refused.at).toLocaleString()}. Check the setting, redeploy, then
                look the tracks up again. MusicBrainz lookups still work.
              </Alert>
            )}
            {sound.enabled ? (
              <>
                {!musicBrainzOn && <Text size="sm">Used only while MusicBrainz is on.</Text>}
                <Button variant="default" loading={busy} onClick={() => onSet(false)}>
                  Turn off AcoustID
                </Button>
              </>
            ) : (
              <>
                <Text size="sm">
                  Used only when MusicBrainz cannot settle a track, or when you ask.
                </Text>
                <Text size="sm">
                  <b>Sent to acoustid.org:</b> a fingerprint of the sound, the track&apos;s length
                  and your two keys.
                </Text>
                <Text size="sm">
                  <b>Never sent:</b> your audio, tags, file names or folders.
                </Text>
                <Text size="sm">Lookups are tied to your AcoustID account.</Text>
                <Button loading={busy} onClick={() => onSet(true)}>
                  Turn on AcoustID
                </Button>
              </>
            )}
          </>
        )}
      </Stack>
    </Card>
  );
}

function CoverCard({
  covers,
  busy,
  onSet,
}: {
  covers: CoverProvider;
  busy: boolean;
  onSet: (enabled: boolean) => void;
}) {
  return (
    <Card withBorder radius="md" padding="md" role="group" aria-label="Cover Art Archive">
      <Stack gap="xs" align="flex-start">
        <Title order={4}>Cover Art Archive</Title>
        {covers.refused && (
          <Alert color="red">
            The Cover Art Archive refused the request on{' '}
            {new Date(covers.refused.at).toLocaleString()}. Look the covers up again later.
          </Alert>
        )}
        <Text size="sm">
          Finds front covers for releases you have chosen. Off until you turn it on. It sends the
          release&apos;s MusicBrainz ID and TrackLedger&apos;s name, version and project address. The
          archive also sees your internet address. Nothing about your files is sent.{' '}
          <b>Covers remain the copyright of their owners.</b> They are stored on your NAS only.
        </Text>
        {covers.enabled ? (
          <Button variant="default" loading={busy} onClick={() => onSet(false)}>
            Turn off Cover Art Archive
          </Button>
        ) : (
          <Button loading={busy} onClick={() => onSet(true)}>
            Turn on Cover Art Archive
          </Button>
        )}
      </Stack>
    </Card>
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
            onOpenTidying={() => onPick('problems')}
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
