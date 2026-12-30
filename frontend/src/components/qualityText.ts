import type { Quality, QualityReading, SignName, SignState } from '../api';
import { formatClock } from '../playback/describe';

/** Words for the signs of poor audio. Every one is a thing to check, never a verdict. */

export const SIGNS_DO_NOT_CHOOSE = 'These do not affect the suggested copy.';

export const SIGN_STATE_LABEL: Record<Exclude<SignState, 'sign'>, string> = {
  none: 'Nothing found',
  unknown: 'Could not tell',
  failed: 'Failed',
  unavailable: 'Not available',
  not_checked: 'Not checked',
};

export const SIGNS: {
  key: SignName;
  title: string;
  group: string;
  /** How a filter option begins. */
  prefix: string;
  /** What a sign is called, for a reading that can give one. */
  sign: string | null;
}[] = [
  {
    key: 'transcode',
    title: 'Where the high sound stops',
    group: 'Where the high sound stops',
    prefix: 'High sound',
    sign: null,
  },
  {
    key: 'clipping',
    title: 'May be clipped',
    group: 'Clipping',
    prefix: 'Clipping',
    sign: 'May be clipped',
  },
];

/** Nothing is stored as unavailable, so a filter for it would always be empty. */
const FILTERED = Object.entries(SIGN_STATE_LABEL).filter(([state]) => state !== 'unavailable');

/** A closed filter shows one label, so each names its reading. */
export const SIGN_FILTER_OPTIONS = [
  { value: '', label: 'Any' },
  ...SIGNS.map((sign) => ({
    group: sign.group,
    items: [
      ...(sign.sign ? [{ value: `${sign.key}:sign`, label: sign.sign }] : []),
      ...FILTERED.map(([state, label]) => ({
        value: `${sign.key}:${state}`,
        label: `${sign.prefix}: ${label.toLowerCase()}`,
      })),
    ],
  })),
];

export const signFilterLabel = (value: string) =>
  SIGN_FILTER_OPTIONS.flatMap((option) => ('items' in option ? option.items : [option])).find(
    (option) => option.value === value,
  )?.label ?? value;

export interface SignLine {
  words: string;
  /** Something was found that is worth checking. */
  sign: boolean;
}

const kilohertz = (hertz: string | number) => String(Number((Number(hertz) / 1000).toFixed(1)));

const sentence = (text: string) => `${text.replace(/\.$/, '')}.`;

type Name = 'bandwidth' | SignName;

/** Words that do not depend on which reading it is, or null for a measured one. */
function unmeasured(reading: QualityReading): string | null {
  switch (reading.state) {
    case 'not_checked':
      return 'Not checked yet.';
    case 'unavailable':
      return 'Not available: FFmpeg is not installed.';
    case 'failed':
      return reading.reason_text ? `Failed: ${sentence(reading.reason_text)}` : 'Failed.';
    default:
      return null;
  }
}

function couldNotTell(reading: QualityReading): string {
  const stopsAt = reading.detail.stops_at;
  switch (reading.reason) {
    case 'hidden_by_codec':
      return 'Could not tell. MP3 and AAC smooth over clipping that was in the original.';
    case 'stops_sharply':
      return `Could not tell. The sound stops sharply${
        stopsAt === undefined ? '' : ` at about ${kilohertz(stopsAt)} kHz`
      }. A lossy source does this, and so do some masters and old recordings.`;
    case 'stops_with_gaps':
      return `Could not tell. The sound stops sharply${
        stopsAt === undefined ? '' : ` at about ${kilohertz(stopsAt)} kHz`
      }, with gaps below it. MP3 and AAC do this, and so does music with thin passages or mixed sources.`;
    case 'made_of_steps':
      return 'Could not tell. The sound has flat steps of its own, as some electronic music does.';
    case 'fades':
      return 'Could not tell. There is too little high sound to judge by.';
    case 'too_quiet':
      return 'Could not tell. Too quiet or too short.';
    case 'low_rate':
      return 'Could not tell. The sample rate is too low.';
    default:
      return reading.reason_text
        ? `Could not tell. ${sentence(reading.reason_text)}`
        : 'Could not tell.';
  }
}

function full(name: Name, reading: QualityReading): string {
  const other = unmeasured(reading);
  if (other) return other;
  if (reading.state === 'unknown') return couldNotTell(reading);
  if (name === 'bandwidth') {
    return reading.value === null
      ? 'Could not tell.'
      : `Sound up to about ${kilohertz(reading.value)} kHz.`;
  }
  if (name === 'clipping') {
    return reading.state === 'sign'
      ? `May be clipped: ${Number(reading.value).toLocaleString()} peaks are cut off flat. Some music is made this way on purpose.`
      : 'No sign of clipping.';
  }
  return reading.state === 'none'
    ? 'The sound reaches the top. A good MP3 or AAC source can look the same.'
    : couldNotTell(reading);
}

function short(name: Name, reading: QualityReading): string {
  const other = unmeasured(reading);
  if (other) return other.replace(/\.$/, '');
  if (name === 'bandwidth') {
    // A reading that could not be made has no figure, and the other two say why.
    return reading.value === null || reading.state === 'unknown'
      ? ''
      : `Up to ${kilohertz(reading.value)} kHz`;
  }
  if (name === 'transcode') {
    return reading.state === 'none' ? 'High sound: nothing found' : 'High sound: could not tell';
  }
  if (reading.state === 'sign') return 'May be clipped';
  return reading.state === 'unknown' ? 'Clipping: could not tell' : 'No sign of clipping';
}

const present = (quality: Quality) =>
  (['bandwidth', 'clipping', 'transcode'] as const).flatMap((name) => {
    const reading = quality[name];
    return reading ? [{ name, reading }] : [];
  });

export const notChecked = (quality: Quality) =>
  present(quality).some(({ reading }) => reading.state === 'not_checked');

/**
 * One line for each thing to say; readings that say the same thing share it. Without a
 * decoder, a reading never made cannot be made, and says so.
 */
export function signLines(
  quality: Quality,
  length: 'full' | 'short',
  available = true,
): SignLine[] {
  const words = length === 'full' ? full : short;
  const lines = new Map<string, boolean>();
  for (const { name, reading } of present(quality)) {
    const said = words(
      name,
      !available && reading.state === 'not_checked'
        ? { ...reading, state: 'unavailable' }
        : reading,
    );
    const found = name === 'clipping' && reading.state === 'sign';
    if (said) lines.set(said, lines.get(said) === true || found);
  }
  return [...lines].map(([text, sign]) => ({ words: text, sign }));
}

/** How the readings were made, or null where none has been. */
export function methodWords(quality: Quality): string | null {
  const made = present(quality).find(({ reading }) => reading.algorithm !== null)?.reading;
  if (!made) return null;
  const { from, seconds } = made.detail;
  const part =
    from === undefined || seconds === undefined
      ? ''
      : `, measured from ${formatClock(from)} to ${formatClock(from + seconds)}`;
  return `Signs to check, not facts. Method ${made.algorithm} ${made.version}${part}.`;
}

/** The figures behind the readings. */
export function measurements({ bandwidth, clipping, transcode }: Quality): [string, string][] {
  const rows: [string, string][] = [];
  const drop = transcode?.detail.drop ?? bandwidth.detail.drop;
  const gaps = transcode?.detail.gaps;
  const peak = clipping.detail.peak;
  const flat = clipping.detail.flat_peaks ?? clipping.value;
  if (drop !== undefined) rows.push(['Drop where the sound stops', `${drop} dB`]);
  if (gaps !== undefined) {
    rows.push(['Share of frames with gaps', `${Number((gaps * 100).toFixed(1))}%`]);
  }
  if (peak !== undefined) rows.push(['Peak level', `${peak} of full scale`]);
  if (flat !== null) rows.push(['Flat peaks', Number(flat).toLocaleString()]);
  return rows;
}
