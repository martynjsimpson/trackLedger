// WORK-023, the parts that are logic: the stored preference, the pure edits of
// the column list, the sort options, and what a cell says when its value is
// not there. Runs in the default node environment: nothing here needs a DOM,
// and cells are rendered to static markup (the StateBadge approach).
import { MantineProvider } from '@mantine/core';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import type { CatalogueFile } from '../src/api';
import {
  addColumn, ALL_COLUMN_IDS, COLUMNS, isCatalogueColumnId, MINIMUM_COLUMN, moveColumn, removeColumn,
  SORT_OPTIONS, type CatalogueColumnId,
} from '../src/catalogueColumns';
import {
  CATALOGUE_COLUMNS_PREFERENCE, DEFAULT_CATALOGUE_COLUMNS, parseCatalogueColumns, parsePreference,
  serializePreference,
} from '../src/preferences';
import { catalogueFile } from './support/app';

const stored = (value: unknown, v = 1) => JSON.stringify({ v, value });
const file = (overrides: Record<string, unknown> = {}) => catalogueFile('f1', overrides) as unknown as CatalogueFile;
const cell = (id: CatalogueColumnId, f: CatalogueFile) =>
  renderToStaticMarkup(<MantineProvider>{COLUMNS[id].render(f)}</MantineProvider>);
const text = (html: string) => html.replace(/<style[\s\S]*?<\/style>/g, '').replace(/<[^>]*>/g, '').replace(/&#x27;|&quot;/g, "'").trim();

describe('the default configuration (WORK-023)', () => {
  it('is today\'s columns in today\'s order, with Playback last', () => {
    expect([...DEFAULT_CATALOGUE_COLUMNS]).toEqual([
      'artist', 'title', 'album', 'container', 'duration_seconds', 'bitrate_bps', 'size_bytes', 'state', 'playback',
    ]);
    expect(DEFAULT_CATALOGUE_COLUMNS.map((id) => COLUMNS[id].label)).toEqual([
      'Artist', 'Title', 'Album', 'Format', 'Time', 'Rate', 'Size', 'State', 'Playback',
    ]);
  });

  it('is frozen, so no caller can edit what every fallback shares', () => {
    expect(Object.isFrozen(DEFAULT_CATALOGUE_COLUMNS)).toBe(true);
  });
});

describe('parseCatalogueColumns: every failure lands on the one default (WORK-023)', () => {
  it.each([
    ['nothing stored', undefined],
    ['unparseable JSON', '{bad'],
    ['a JSON scalar', '7'],
    ['a JSON null', 'null'],
    ['a bare array instead of the envelope', '["title"]'],
    ['a different version', stored(['title', 'artist'], 2)],
    ['no version', JSON.stringify({ value: ['title'] })],
    ['a payload that is not an array', stored('title')],
    ['an object payload', stored({ 0: 'title' })],
    ['an empty list', stored([])],
    ['a list with nothing recognisable', stored(['gone', 7, null, 'constructor'])],
  ])('returns the identical default for %s', (_name, input) => {
    expect(parseCatalogueColumns(input)).toBe(DEFAULT_CATALOGUE_COLUMNS);
  });

  it('drops unknown, non-string and duplicate entries and keeps the rest in order', () => {
    expect([...parseCatalogueColumns(stored(['gone', 'sha256', 'title', 'sha256', 7, 'constructor']))])
      .toEqual(['sha256', 'title']);
  });

  it.each(['constructor', '__proto__', 'toString', 'hasOwnProperty', 'valueOf'])(
    'rejects the inherited name "%s" rather than treating it as a column',
    (name) => {
      expect(isCatalogueColumnId(name)).toBe(false);
      expect([...parseCatalogueColumns(stored([name, 'title']))]).toEqual(['title']);
    },
  );

  it('restores the minimum column at the front when a hand-edited list lacks it', () => {
    expect([...parseCatalogueColumns(stored(['year']))]).toEqual(['title', 'year']);
    expect([...parseCatalogueColumns(stored(['year', 'artist']))]).toEqual(['title', 'year', 'artist']);
  });

  it('keeps a valid list exactly as chosen, in the chosen order', () => {
    const chosen = ['playback', 'title', 'sha256', 'artist'];
    expect([...parseCatalogueColumns(stored(chosen))]).toEqual(chosen);
  });

  it('never throws, whatever it is given', () => {
    for (const junk of ['', ' ', '\u0000', '{"v":1}', '{"v":1,"value":null}', '{"v":"1","value":["title"]}', 'undefined']) {
      expect(() => parseCatalogueColumns(junk)).not.toThrow();
    }
  });

  it('round-trips through its own serialisation, under the namespaced key', () => {
    const chosen = ['title', 'year', 'playback'] as const;
    const out = CATALOGUE_COLUMNS_PREFERENCE.serialize(chosen);
    expect(JSON.parse(out)).toEqual({ v: 1, value: chosen });
    expect([...CATALOGUE_COLUMNS_PREFERENCE.deserialize(out)]).toEqual([...chosen]);
    expect(CATALOGUE_COLUMNS_PREFERENCE.key).toBe('trackledger:pref:catalogue-columns');
    expect(serializePreference(3, [1])).toBe('{"v":3,"value":[1]}');
  });

  it('the generic parser falls back to the default when validation rejects the payload', () => {
    const descriptor = { version: 1, defaultValue: 'fallback', validate: (p: unknown) => (p === 'ok' ? 'ok' : undefined) };
    expect(parsePreference(descriptor, stored('ok'))).toBe('ok');
    expect(parsePreference(descriptor, stored('nope'))).toBe('fallback');
  });
});

describe('editing the column list (WORK-023)', () => {
  const three: CatalogueColumnId[] = ['artist', 'title', 'album'];

  it('moves a column one place and never off either end', () => {
    expect(moveColumn(three, 'album', -1)).toEqual(['artist', 'album', 'title']);
    expect(moveColumn(three, 'artist', 1)).toEqual(['title', 'artist', 'album']);
    expect(moveColumn(three, 'artist', -1)).toBe(three);
    expect(moveColumn(three, 'album', 1)).toBe(three);
    expect(moveColumn(three, 'year', 1)).toBe(three);
  });

  it('removes a column, but never the last one the row is identified by', () => {
    expect(removeColumn(three, 'album')).toEqual(['artist', 'title']);
    expect(removeColumn(three, MINIMUM_COLUMN)).toBe(three);
    expect(removeColumn(['title'], 'title')).toEqual(['title']);
    // Removing everything else one by one can never empty the list.
    let columns: readonly CatalogueColumnId[] = [...DEFAULT_CATALOGUE_COLUMNS];
    for (const id of [...columns]) columns = removeColumn(columns, id);
    expect(columns).toEqual(['title']);
  });

  it('adds a column at the end, and adding one already shown changes nothing', () => {
    expect(addColumn(three, 'year')).toEqual(['artist', 'title', 'album', 'year']);
    expect(addColumn(three, 'title')).toBe(three);
  });

  it('never mutates the list it was given', () => {
    const frozen = Object.freeze([...three]);
    expect(() => { moveColumn(frozen, 'album', -1); removeColumn(frozen, 'album'); addColumn(frozen, 'year'); }).not.toThrow();
    expect(frozen).toEqual(three);
  });
});

describe('the registry and the sort options (WORK-023, WORK-032)', () => {
  it('offers the sort dropdown exactly the server\'s sortable keys, in the order it has always had', () => {
    expect(SORT_OPTIONS.map((o) => o.label)).toEqual([
      'Path', 'Artist', 'Title', 'Album', 'Size', 'Duration', 'Bitrate', 'First seen',
    ]);
    expect(SORT_OPTIONS.map((o) => o.value)).toEqual([
      'path', 'artist', 'title', 'album', 'size', 'duration', 'bitrate', 'added',
    ]);
  });

  it('sorts Time and Rate by the server keys duration and bitrate, not the field names', () => {
    expect(COLUMNS.duration_seconds.sortKey).toBe('duration');
    expect(COLUMNS.bitrate_bps.sortKey).toBe('bitrate');
    expect(COLUMNS.size_bytes.sortKey).toBe('size');
    expect(SORT_OPTIONS.some((o) => o.value === 'duration_seconds' || o.value === 'bitrate_bps')).toBe(false);
  });

  it('does not offer a sort the server cannot do: Format, State and Playback have no key', () => {
    for (const id of ['container', 'state', 'playback'] as const) expect(COLUMNS[id].sortKey).toBeUndefined();
  });

  it('is independent of what is shown: the options are built from the registry, never from a column list', () => {
    // Hiding the Artist column must not remove Artist from the options. The
    // options are a module constant that takes no argument, so there is
    // nothing a column choice could narrow.
    expect(SORT_OPTIONS.map((o) => o.value)).toContain('artist');
    expect(ALL_COLUMN_IDS).toContain('artist');
  });

  it('gives every column a label and a render, and lists every id the registry holds', () => {
    expect(ALL_COLUMN_IDS.sort()).toEqual(Object.keys(COLUMNS).sort());
    for (const id of ALL_COLUMN_IDS) {
      expect(COLUMNS[id].label.length).toBeGreaterThan(0);
      expect(typeof COLUMNS[id].render).toBe('function');
    }
    expect(MINIMUM_COLUMN).toBe('title');
  });
});

describe('a missing value says which kind of missing it is (WORK-023, CAT-04)', () => {
  const absent = {
    notAnalysed: file({ parse_status: null, sample_rate_hz: null }),
    malformed: file({ parse_status: 'malformed', sample_rate_hz: null }),
    unavailable: file({ parse_status: 'ok', sample_rate_hz: null }),
  };

  it('renders not analysed, malformed and unavailable as three different things', () => {
    const says = Object.values(absent).map((f) => text(cell('sample_rate_hz', f)));
    expect(says).toEqual(['not analysed', 'malformed', 'unavailable']);
    expect(new Set(says).size).toBe(3);
  });

  it('never renders an absent number as a number, a zero or an empty cell', () => {
    for (const f of Object.values(absent)) {
      for (const id of ['sample_rate_hz', 'channels', 'bit_depth', 'bitrate_mode', 'bitrate_source', 'sha256'] as const) {
        const f2 = file({ ...f, channels: null, bit_depth: null, bitrate_mode: null, bitrate_source: null, sha256: null, parse_status: f.parse_status, lossless: true });
        const out = text(cell(id, f2));
        expect(out, id).not.toBe('');
        expect(out, id).not.toMatch(/^0\b|\b0 Hz|0-bit/);
      }
    }
  });

  it('says n/a, not unavailable, for a property that cannot exist for this kind of file', () => {
    // Bit depth is for lossless codecs only: a lossy file does not "lack" it.
    expect(text(cell('bit_depth', file({ parse_status: 'ok', lossless: false, bit_depth: null })))).toBe('n/a');
    expect(text(cell('bit_depth', file({ parse_status: 'ok', lossless: true, bit_depth: null })))).toBe('unavailable');
    expect(text(cell('bit_depth', file({ parse_status: null, lossless: false, bit_depth: null })))).toBe('not analysed');
  });

  it('says unknown, not unavailable, for compression it could not tell', () => {
    expect(text(cell('lossless', file({ parse_status: 'ok', lossless: null })))).toBe('unknown');
    expect(text(cell('lossless', file({ parse_status: null, lossless: null })))).toBe('not analysed');
  });

  it('names an unreadable or unsupported file as such', () => {
    expect(text(cell('channels', file({ parse_status: 'unreadable', channels: null })))).toBe('unreadable');
    expect(text(cell('channels', file({ parse_status: 'unsupported_format', channels: null })))).toBe('unsupported');
  });

  it('treats a tag that is simply not set on an analysed file as an ordinary dash, but a broken file as broken', () => {
    expect(text(cell('genre', file({ parse_status: 'ok', genre: null })))).toBe('—');
    expect(text(cell('genre', file({ parse_status: 'malformed', genre: null })))).toBe('malformed');
    expect(text(cell('genre', file({ parse_status: null, genre: null })))).toBe('not analysed');
    expect(text(cell('genre', file({ parse_status: 'ok', genre: 'Dub' })))).toBe('Dub');
  });

  it('says the tag-less file has no tags only when it was actually analysed', () => {
    expect(text(cell('has_tags', file({ parse_status: 'ok', has_tags: false })))).toBe('No tags');
    expect(text(cell('has_tags', file({ parse_status: null, has_tags: false })))).toBe('not analysed');
  });

  it('shows a real value as itself, with its codec where the number is per codec', () => {
    expect(text(cell('sample_rate_hz', file({ sample_rate_hz: 44100 })))).toBe('44100 Hz');
    expect(text(cell('bit_depth', file({ bit_depth: 24, audio_codec: 'flac' })))).toBe('24-bit· FLAC');
    expect(text(cell('bitrate_bps', file({ bitrate_bps: 320000 })))).toBe('320k');
    expect(text(cell('duration_seconds', file({ duration_seconds: 200 })))).toBe('3:20');
    expect(text(cell('duration_seconds', file({ duration_seconds: null })))).toBe('—');
  });

  it('shows the digest shortened', () => {
    expect(text(cell('sha256', file({ sha256: 'a'.repeat(64) })))).toBe(`${'a'.repeat(12)}…`);
  });
});
