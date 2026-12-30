import { Alert, Card, Group, Stack, Switch, Text } from '@mantine/core';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { api, type CoverProvider, type MetadataSummary, type SoundProvider } from '../api';

/** The switches for the online services, each beside what that service is sent. */

const REFUSED = {
  application_key: 'application key',
  user_key: 'user key',
  access: 'request',
};

export function SoundRefused({ sound }: { sound: SoundProvider }) {
  if (!sound.configured || !sound.refused) return null;
  return (
    <Alert color="red">
      AcoustID refused the {REFUSED[sound.refused.because]} on{' '}
      {new Date(sound.refused.at).toLocaleString()}. Check the setting, redeploy, then look the
      tracks up again. MusicBrainz lookups still work.
    </Alert>
  );
}

export function CoverRefused({ covers }: { covers: CoverProvider }) {
  if (!covers.refused) return null;
  return (
    <Alert color="red">
      The Cover Art Archive refused the request on{' '}
      {new Date(covers.refused.at).toLocaleString()}. Look the covers up again later.
    </Alert>
  );
}

export function OnlineServices({ summary }: { summary: MetadataSummary }) {
  const { provider, sound, covers } = summary;
  return (
    <Stack gap="md">
      <Service name="MusicBrainz" providerKey={provider.key} enabled={provider.enabled}>
        <Text size="sm">
          MusicBrainz is a free, open music encyclopaedia. If you turn this on, TrackLedger asks it
          about the tracks you choose.
        </Text>
        <Text size="sm">
          <b>Sent to musicbrainz.org:</b> artist, title and approximate duration, or the MusicBrainz
          ID or ISRC already in the file; and TrackLedger&apos;s name, version and project address.
          MusicBrainz also sees your internet address.
        </Text>
        <Text size="sm">
          <b>Never sent:</b> your audio, file names, folders, or anything about you.
        </Text>
        <Text size="sm">
          Nothing is sent until you start a lookup. You can turn this off at any time. What was
          found is kept.
        </Text>
      </Service>

      <Service
        name="AcoustID"
        providerKey={sound.key}
        enabled={sound.enabled}
        setUp={sound.configured}
      >
        <SoundRefused sound={sound} />
        {!sound.configured && (
          <Text size="sm">
            Identifying by sound is not set up. It needs two free keys from AcoustID, added to your
            deployment settings: {sound.missing.join(' and ')}. Everything else works without it.
          </Text>
        )}
        {sound.enabled && !provider.enabled && (
          <Text size="sm">AcoustID is used only while MusicBrainz is on.</Text>
        )}
        <Text size="sm">
          Identifies tracks by how they sound. Used only when MusicBrainz cannot settle a track, or
          when you ask.
        </Text>
        <Text size="sm">
          <b>Sent to acoustid.org:</b> a fingerprint of the sound, the track&apos;s length and your
          two keys.
        </Text>
        <Text size="sm">
          <b>Never sent:</b> your audio, tags, file names or folders.
        </Text>
        <Text size="sm">Lookups are tied to your AcoustID account.</Text>
      </Service>

      <Service name="Cover Art Archive" providerKey={covers.key} enabled={covers.enabled}>
        <CoverRefused covers={covers} />
        <Text size="sm">
          Finds front covers for releases you have chosen. Off until you turn it on. It sends the
          release&apos;s MusicBrainz ID and TrackLedger&apos;s name, version and project address.
          The archive also sees your internet address. Nothing about your files is sent.{' '}
          <b>Covers remain the copyright of their owners.</b> They are stored on your NAS only.
        </Text>
      </Service>
    </Stack>
  );
}

function Service({
  name,
  providerKey,
  enabled,
  setUp = true,
  children,
}: {
  name: string;
  providerKey: string;
  enabled: boolean;
  setUp?: boolean;
  children: ReactNode;
}) {
  const client = useQueryClient();
  const save = useMutation({
    mutationFn: (value: boolean) => api.setMetadataProvider(providerKey, value),
    // Reloaded after a failure too, so the switch shows what is stored.
    onSettled: () => client.invalidateQueries({ queryKey: ['metadata-summary'] }),
  });
  const state = setUp ? (enabled ? 'On' : 'Off') : enabled ? 'On, but not set up' : 'Not set up';

  return (
    <Card withBorder radius="md" padding="md" role="group" aria-label={name}>
      <Stack gap="xs" align="flex-start">
        <Group gap="sm">
          <Switch
            label={name}
            fw={600}
            checked={enabled}
            // A service left on whose keys have since gone can still be turned off.
            disabled={save.isPending || (!setUp && !enabled)}
            onChange={(event) => save.mutate(event.currentTarget.checked)}
          />
          <Text size="sm" c="dimmed">
            {state}
          </Text>
        </Group>
        {save.error && <Alert color="red">{save.error.message}</Alert>}
        {children}
      </Stack>
    </Card>
  );
}
