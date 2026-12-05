import { ActionIcon, Group } from '@mantine/core';
import type { CatalogueFile, GroupMember, PairSide } from '../api';
import { usePlayback } from '../playback/PlaybackProvider';
import { toPlaybackItem, type PlaybackItem } from '../playback/playbackState';
import { displayTitle } from '../playback/describe';
import { isPlayRequested } from '../playback/mediaState';

export function FileControls({ file }: { file: CatalogueFile | GroupMember | PairSide }) {
  if (!file.playable) return null;
  const item = toPlaybackItem(
    'id' in file
      ? file
      : !('tags' in file)
        ? { ...file, id: file.file_id }
        : {
            ...file,
            id: file.file_id,
            title: file.tags.title ?? null,
            artist: file.tags.artist ?? null,
            album: file.tags.album ?? null,
            codec: null,
            bitrate_mode: null,
          },
  );
  return <Controls item={item} />;
}

function Controls({ item }: { item: PlaybackItem }) {
  const { state, media, play, togglePause, command } = usePlayback();
  const current = state.current?.fileId === item.fileId && state.current.revision === item.revision;
  const pause = current && isPlayRequested(media.status);
  const name = displayTitle(item);
  return (
    <Group
      gap={4}
      wrap="nowrap"
      onClick={(e) => e.stopPropagation()}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') e.stopPropagation();
      }}
    >
      <ActionIcon
        variant={current ? 'filled' : 'subtle'}
        aria-current={current}
        aria-label={`${pause ? 'Pause' : 'Play'} ${name}`}
        title={item.path}
        onClick={() => (pause ? togglePause() : play(item))}
      >
        {pause ? 'Ⅱ' : '▶'}
      </ActionIcon>
      <ActionIcon
        variant="subtle"
        aria-label={`Add ${name} to queue`}
        title="Add to queue"
        onClick={() => command({ type: 'append', item })}
      >
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true">
          <path d="M8 3v10M3 8h10" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
        </svg>
      </ActionIcon>
    </Group>
  );
}
