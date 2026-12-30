import { useLocalStorage } from '@mantine/hooks';
import {
  addColumn,
  isCatalogueColumnId,
  MINIMUM_COLUMN,
  moveColumn,
  removeColumn,
  type CatalogueColumnId,
} from './catalogueColumns';

/**
 * Client-side user preferences (ADR-0027).
 *
 * One module owns every preference: each is a descriptor carrying its key,
 * version, default and validator together, so a call site cannot pair the
 * wrong default with the wrong key, and components touch a preference only
 * through the hook below.
 *
 * Stored as `{"v": <version>, "value": <payload>}` under
 * `trackledger:pref:<name>`. A stored value is read four ways and three of
 * them are the default: the key is absent, the JSON does not parse, `v` is not
 * the version this code expects, or the payload fails validation. Nothing is
 * ever migrated between versions: a preference carries nothing the user cannot
 * re-set in seconds, so discarding is the correct migration. That reasoning
 * is for preferences only and must not be cited for durable state.
 */

const NAMESPACE = 'trackledger:pref:';

export interface PreferenceDescriptor<T> {
  readonly key: string;
  readonly version: number;
  /** One frozen constant, because `useLocalStorage` reaches the default by two
   * paths: `deserialize` runs only when a stored string exists, and an absent
   * key returns `defaultValue` directly. */
  readonly defaultValue: T;
  /** The validated payload, or undefined if it is not usable. */
  readonly validate: (payload: unknown) => T | undefined;
  /** Module-level constants (built once per descriptor): they sit in
   * `useLocalStorage`'s dependency arrays, so a fresh function per render
   * would make the hook churn. */
  readonly serialize: (value: T) => string;
  readonly deserialize: (stored: string | undefined) => T;
}

/**
 * Pure: a stored string (or its absence) to a usable value. Every failure
 * lands on `defaultValue`; this never throws.
 */
export function parsePreference<T>(
  descriptor: Pick<PreferenceDescriptor<T>, 'version' | 'defaultValue' | 'validate'>,
  stored: string | undefined,
): T {
  if (stored === undefined) return descriptor.defaultValue;
  let envelope: unknown;
  try {
    envelope = JSON.parse(stored);
  } catch {
    return descriptor.defaultValue;
  }
  if (typeof envelope !== 'object' || envelope === null || Array.isArray(envelope)) {
    return descriptor.defaultValue;
  }
  const { v, value } = envelope as { v?: unknown; value?: unknown };
  if (v !== descriptor.version) return descriptor.defaultValue;
  return descriptor.validate(value) ?? descriptor.defaultValue;
}

/** Pure: a value to the string that is stored. */
export function serializePreference(version: number, value: unknown): string {
  return JSON.stringify({ v: version, value });
}

function definePreference<T>(
  name: string,
  version: number,
  defaultValue: T,
  validate: (payload: unknown) => T | undefined,
): PreferenceDescriptor<T> {
  return {
    key: `${NAMESPACE}${name}`,
    version,
    defaultValue,
    validate,
    serialize: (value) => serializePreference(version, value),
    deserialize: (stored) => parsePreference({ version, defaultValue, validate }, stored),
  };
}

function usePreference<T>(descriptor: PreferenceDescriptor<T>) {
  return useLocalStorage<T>({
    key: descriptor.key,
    defaultValue: descriptor.defaultValue,
    deserialize: descriptor.deserialize,
    serialize: descriptor.serialize,
    // The default (true) returns the default on first render and the stored
    // value only after an effect: a flash of the wrong columns on every load.
    // There is no server rendering here, so its purpose does not apply.
    getInitialValueInEffect: false,
  });
}

// ---------------------------------------------------------------------------
// catalogue-columns
// ---------------------------------------------------------------------------

/** Today's table, in today's order. Playback is last (WORK-034). */
export const DEFAULT_CATALOGUE_COLUMNS: readonly CatalogueColumnId[] = Object.freeze([
  'artist',
  'title',
  'album',
  'container',
  'duration_seconds',
  'bitrate_bps',
  'size_bytes',
  'state',
  'playback',
] as const);

/**
 * The user's ordered, positive list of column ids. Within a version drift is
 * absorbed, not a version event: an id the registry no longer has is dropped
 * and the rest kept; a field added since is simply absent, because the user
 * did not choose it. Duplicates keep their first place. If nothing survives
 * the default is used. The minimum column is restored at the front if a
 * hand-edited value lacks it, so a stored list can never leave a row
 * unidentified.
 */
export function validateCatalogueColumns(payload: unknown): readonly CatalogueColumnId[] | undefined {
  if (!Array.isArray(payload)) return undefined;
  const kept: CatalogueColumnId[] = [];
  for (const entry of payload as unknown[]) {
    if (isCatalogueColumnId(entry) && !kept.includes(entry)) kept.push(entry);
  }
  if (kept.length === 0) return undefined;
  if (!kept.includes(MINIMUM_COLUMN)) kept.unshift(MINIMUM_COLUMN);
  return Object.freeze(kept);
}

export const CATALOGUE_COLUMNS_PREFERENCE = definePreference<readonly CatalogueColumnId[]>(
  'catalogue-columns',
  1,
  DEFAULT_CATALOGUE_COLUMNS,
  validateCatalogueColumns,
);

/** Pure: a stored string to the columns to show. Exported for tests. */
export function parseCatalogueColumns(stored: string | undefined): readonly CatalogueColumnId[] {
  return CATALOGUE_COLUMNS_PREFERENCE.deserialize(stored);
}

/**
 * The catalogue's column configuration. Components use this and nothing else.
 * The result must never enter a server request or a query key.
 */
export function useCatalogueColumns() {
  const [columns, setColumns] = usePreference(CATALOGUE_COLUMNS_PREFERENCE);
  return {
    columns,
    isDefault: columns === DEFAULT_CATALOGUE_COLUMNS || columns.join() === DEFAULT_CATALOGUE_COLUMNS.join(),
    add: (id: CatalogueColumnId) => setColumns(addColumn(columns, id)),
    remove: (id: CatalogueColumnId) => setColumns(removeColumn(columns, id)),
    move: (id: CatalogueColumnId, delta: -1 | 1) => setColumns(moveColumn(columns, id, delta)),
    reset: () => setColumns(DEFAULT_CATALOGUE_COLUMNS),
  };
}

// ---------------------------------------------------------------------------
// key-notation
// ---------------------------------------------------------------------------

export type KeyNotation = 'camelot' | 'open_key' | 'none';

const KEY_NOTATION_PREFERENCE = definePreference<KeyNotation>(
  'key-notation',
  1,
  'camelot',
  (payload) =>
    payload === 'camelot' || payload === 'open_key' || payload === 'none' ? payload : undefined,
);

/** What is shown beside a key. It never enters a request. */
export function useKeyNotation() {
  return usePreference(KEY_NOTATION_PREFERENCE);
}
