import { useKeyNotation, type KeyNotation } from '../preferences';

/**
 * Camelot and Open Key are only ever shown beside a key. Tags, proposals and
 * requests hold the standard name.
 */

const KEYS = [
  'C', 'Db', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B',
  'Cm', 'C#m', 'Dm', 'Ebm', 'Em', 'Fm', 'F#m', 'Gm', 'G#m', 'Am', 'Bbm', 'Bm',
];

export function notationOf(key: string, notation: KeyNotation): string | null {
  const index = KEYS.indexOf(key);
  if (index < 0 || notation === 'none') return null;
  const n = index % 12;
  const minor = index >= 12;
  if (notation === 'camelot') {
    return `${((7 * n + (minor ? 4 : 7)) % 12) + 1}${minor ? 'A' : 'B'}`;
  }
  return `${((7 * n + (minor ? 9 : 0)) % 12) + 1}${minor ? 'm' : 'd'}`;
}

/** A key with the chosen notation in brackets, for places that hold only a string. */
export function useKeyWords(): (key: string) => string {
  const [notation] = useKeyNotation();
  return (key) => {
    const beside = notationOf(key, notation);
    return beside ? `${key} (${beside})` : key;
  };
}

/** The notation alone, after a key that is already written out. */
export function KeyBeside({ value }: { value: string }) {
  const [notation] = useKeyNotation();
  const beside = notationOf(value, notation);
  return beside && ` (${beside})`;
}
