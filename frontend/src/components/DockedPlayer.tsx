import { SeekBar } from './SeekBar';
import { QueueToggle } from './QueueToggle';
import { useState, type ReactNode } from 'react';
import {
  ActionIcon,
  AppShell,
  Badge,
  Box,
  Flex,
  Group,
  getDefaultZIndex,
  Image,
  Loader,
  Slider,
  Stack,
  Text,
} from '@mantine/core';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';
import { usePlayback, usePlaybackClock } from '../playback/PlaybackProvider';
import {
  codecLabel,
  describeFailure,
  displayArtist,
  displayTitle,
  formatClock,
  formatLabel,
  qualityLabel,
} from '../playback/describe';
import { STATUS_LABEL, isPlayRequested, type MediaStatus } from '../playback/mediaState';

/**
 * The docked player bar.
 *
 * Renders only content: the `<audio>` element lives in `PlaybackProvider`, so
 * nothing here can remount it. Layout space is reserved by `AppShell`'s
 * `footer` option (see `PLAYER_FOOTER_HEIGHT`), which also spans the full
 * width including the navigation column.
 *
 * Interaction and arrangement follow the owner's reference (transport left of
 * a seek bar, volume and queue to the right, the track identified at the far
 * left). Nothing of its branding or commerce is borrowed; colours are the
 * app's existing dark theme tokens.
 */

/** Taller on narrow screens, where the controls wrap onto a second row. */
export const PLAYER_FOOTER_HEIGHT = { base: 224, sm: 116 };

const ICON_PROPS = {
  width: 18,
  height: 18,
  viewBox: '0 0 24 24',
  fill: 'currentColor',
  'aria-hidden': true,
} as const;

function PlayIcon() {
  return (
    <svg {...ICON_PROPS}>
      <path d="M8 5v14l11-7z" />
    </svg>
  );
}
function PauseIcon() {
  return (
    <svg {...ICON_PROPS}>
      <path d="M6 5h4v14H6zM14 5h4v14h-4z" />
    </svg>
  );
}
function PreviousIcon() {
  return (
    <svg {...ICON_PROPS}>
      <path d="M6 5h2v14H6zM9 12l10 7V5z" />
    </svg>
  );
}
function NextIcon() {
  return (
    <svg {...ICON_PROPS}>
      <path d="M16 5h2v14h-2zM5 5v14l10-7z" />
    </svg>
  );
}
function VolumeIcon({ muted }: { muted: boolean }) {
  return (
    <svg {...ICON_PROPS}>
      <path d="M4 9v6h4l5 4V5L8 9z" />
      {muted ? (
        <path d="M16 9l5 6M21 9l-5 6" stroke="currentColor" strokeWidth="2" fill="none" />
      ) : (
        <path d="M16 8a5 5 0 010 8" stroke="currentColor" strokeWidth="2" fill="none" />
      )}
    </svg>
  );
}

function CloseIcon() {
  return (
    <svg {...ICON_PROPS}>
      <path d="M6 6l12 12M18 6L6 18" stroke="currentColor" strokeWidth="2" fill="none" />
    </svg>
  );
}

/** Distinct text and glyph per state; never colour alone (PRD §7). */
const STATUS_GLYPH: Record<Exclude<MediaStatus, 'idle'>, string> = {
  loading: '…',
  buffering: '…',
  playing: '▶',
  paused: '❚❚',
  ended: '■',
  error: '✕',
};

function StatusIndicator({ status }: { status: Exclude<MediaStatus, 'idle'> }) {
  const busy = status === 'loading' || status === 'buffering';
  return (
    <Group gap={6} wrap="nowrap" data-status={status}>
      {busy ? (
        <Loader size={12} color="gray" aria-hidden="true" />
      ) : (
        <span aria-hidden="true">{STATUS_GLYPH[status]}</span>
      )}
      <Text size="xs" c={status === 'error' ? 'red.4' : 'dimmed'}>
        {STATUS_LABEL[status]}
      </Text>
    </Group>
  );
}

function Artwork({ fileId }: { fileId: string }) {
  const [failed, setFailed] = useState<string | null>(null);
  // Shares the detail drawer's cache entry for the same file.
  const detail = useQuery({ queryKey: ['file', fileId], queryFn: () => api.file(fileId), staleTime: 60_000 });
  const art = detail.data?.artwork.find((a) => a.has_thumbnail) ?? null;
  const showImage = art !== null && failed !== art.sha256;
  return (
    <Box
      w={56}
      h={56}
      style={{
        flex: 'none',
        borderRadius: 'var(--mantine-radius-sm)',
        overflow: 'hidden',
        background: 'var(--mantine-color-dark-5)',
      }}
    >
      {showImage ? (
        <Image
          src={api.artworkUrl(art.sha256)}
          alt="Embedded artwork"
          w={56}
          h={56}
          fit="cover"
          onError={() => setFailed(art.sha256)}
        />
      ) : (
        <Flex h="100%" align="center" justify="center" c="dimmed" role="img" aria-label="No artwork">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
            <path d="M12 3v10.55A4 4 0 1014 17V7h4V3z" />
          </svg>
        </Flex>
      )}
    </Box>
  );
}

function Control({
  label,
  onClick,
  disabled,
  children,
  size = 'lg',
  variant = 'subtle',
}: {
  label: string;
  onClick?: () => void;
  disabled?: boolean;
  children: ReactNode;
  size?: 'md' | 'lg' | 'xl';
  variant?: 'subtle' | 'filled';
}) {
  return (
    <ActionIcon
      variant={variant}
      size={size}
      aria-label={label}
      title={label}
      onClick={onClick}
      disabled={disabled}
    >
      {children}
    </ActionIcon>
  );
}

/** The footer content. Render inside `AppShell` only while there is a current item. */
export function DockedPlayer() {
  const { state, media, command, togglePause, dismiss, seek, setVolume, setMuted } = usePlayback();
  const clock = usePlaybackClock();
  const item = state.current;
  if (!item || media.status === 'idle') return null;

  const status = media.status;
  const title = displayTitle(item);
  const artist = displayArtist(item);
  const playing = isPlayRequested(status);
  const duration = clock.duration;
  const shown = clock.currentTime;
  const canSeek = duration !== null && status !== 'error';

  return (
    <AppShell.Footer p="xs" role="region" aria-label="Player" zIndex={getDefaultZIndex('modal') + 1}>
      <Flex
        h="calc(100% - 36px)"
        gap={4}
        align="center"
        direction={{ base: 'column', sm: 'row' }}
        wrap="nowrap"
      >
        {/* Which physical copy: artwork, title, artist, then format and quality. */}
        <Group gap="sm" wrap="nowrap" style={{ minWidth: 0, flex: '1 1 0', width: '100%' }}>
          <Artwork fileId={item.fileId} />
          <Stack gap={2} style={{ minWidth: 0 }}>
            <Text size="sm" fw={600} truncate title={title}>
              {title}
            </Text>
            <Text size="xs" c={artist ? undefined : 'dimmed'} truncate>
              {artist ?? 'Unknown artist'}
            </Text>
            <Group gap={6} wrap="nowrap">
              <Badge size="xs" variant="outline" radius="sm" title={`Codec: ${codecLabel(item)}`}>
                {formatLabel(item)}
              </Badge>
              <Badge size="xs" variant="light" radius="sm" color={item.lossless === true ? 'teal' : 'gray'}>
                {qualityLabel(item)}
              </Badge>
            </Group>
          </Stack>
        </Group>

        <Stack gap={2} style={{ flex: 'none' }}>
          <Group gap="xs" justify="center" wrap="nowrap">
            <Control
              label="Previous track"
              size="md"
              disabled={!state.history?.length}
              onClick={() => command({ type: 'previous' })}
            >
              <PreviousIcon />
            </Control>
            <Control
              label={playing ? 'Pause' : status === 'ended' ? 'Play again' : 'Play'}
              variant="filled"
              size="xl"
              onClick={togglePause}
              disabled={status === 'error'}
            >
              {playing ? <PauseIcon /> : <PlayIcon />}
            </Control>
            <Control
              label="Next track"
              size="md"
              disabled={!state.queue.length}
              onClick={() => command({ type: 'take', index: 0 })}
            >
              <NextIcon />
            </Control>
          </Group>
        </Stack>

        <Group gap="xs" wrap="nowrap" justify="flex-end" style={{ flex: '1 1 0', width: '100%' }}>
          <StatusIndicator status={status} />
          <Control label={clock.muted ? 'Unmute' : 'Mute'} size="md" onClick={() => setMuted(!clock.muted)}>
            <VolumeIcon muted={clock.muted || clock.volume === 0} />
          </Control>
          <Slider
            w={70}
            style={{ minWidth: 35 }}
            size="sm"
            min={0}
            max={1}
            step={0.05}
            value={clock.muted ? 0 : clock.volume}
            label={null}
            onChange={(v) => {
              if (clock.muted && v > 0) setMuted(false);
              setVolume(v);
            }}
            aria-label="Volume"
            thumbLabel="Volume"
          />
          <QueueToggle />
          <Control label="Dismiss player" size="md" onClick={dismiss}>
            <CloseIcon />
          </Control>
        </Group>
      </Flex>
      {status === 'error' && media.failure ? (
        <Text size="xs" c="red.4" role="alert" ta="center" style={{ maxHeight: 40, overflowY: 'auto' }}>
          <span aria-hidden="true">✕ </span>
          {describeFailure(media.failure, item)}
        </Text>
      ) : (
        <Group gap="xs" wrap="nowrap" align="center">
          <Text size="xs" c="dimmed" w={44} ta="right" aria-label="Elapsed">
            {formatClock(shown)}
          </Text>
          <SeekBar
            revision={item.revision}
            key={item.fileId}
            fileId={item.fileId}
            position={shown}
            duration={canSeek ? duration : null}
            seek={seek}
          />
          <Text size="xs" c="dimmed" w={44} aria-label="Duration">
            {duration === null ? '–:––' : formatClock(duration)}
          </Text>
        </Group>
      )}
    </AppShell.Footer>
  );
}
