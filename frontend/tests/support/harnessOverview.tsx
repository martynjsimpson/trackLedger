import { FileControls } from "../../src/components/FileControls";
import type { CatalogueFile } from "../../src/api";
/**
 * Stands in for OverviewPage in mounted-app tests, because the only way to
 * start playback before WORK-003 ships its row controls is a button that calls
 * `usePlayback().play`. Everything else in the tree is the real application.
 * Overview is the default page and is not what any of these criteria is about.
 */
import { usePlayback } from '../../src/playback/PlaybackProvider';
import { playbackItem } from './app';

export const ITEMS = {
  'flac-a': playbackItem('flac-a'),
  'flac-b': playbackItem('flac-b'),
  aac: playbackItem('aac', {
    path: '/music/untitled.m4a', title: null, artist: null, container: 'mp4', audioCodec: 'aac',
    codec: 'aac-lc', lossless: false, bitrateBps: 256000, bitDepth: null,
  }),
  quarantined: playbackItem('quarantined'),
} as const;

/** Queue lengths in render order, so a test can see a queue emptied before unmount. */
export const queueLog: number[] = [];

export function OverviewPage() {
  const { play, state } = usePlayback();
  return (
    <div>
      <h2>Overview</h2>
      <div onClick={() => { throw new Error("row activated"); }}>
        {["one","two","hidden"].map(id => <FileControls key={id} file={{id, path:id, title:"Copy", playable:id!=="hidden", audio_codec:"flac"} as CatalogueFile} />)}
      </div>
      <output aria-label="Queue length">{state.queue.length}</output>
      {Object.entries(ITEMS).map(([key, item]) => (
        <button key={key} type="button" onClick={() => play(item)}>
          {`Start ${key}`}
        </button>
      ))}
    </div>
  );
}

/**
 * Rendered inside the provider but outside the page switch, so it sees the
 * queue whichever page is showing and until the provider itself unmounts.
 */
export function QueueProbe() {
  const { state } = usePlayback();
  queueLog.push(state.queue.length);
  return null;
}
